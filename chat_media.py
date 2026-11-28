"""Private, normalized chat photos; filenames and camera metadata are never retained."""
import io
import os
from pathlib import Path
import subprocess
import sys

MAX_PHOTOS=4
MAX_BYTES=12*1024*1024


def normalize(raw):
    from PIL import Image, ImageOps
    import warnings
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    Image.MAX_IMAGE_PIXELS=32_000_000
    with warnings.catch_warnings():
        warnings.simplefilter('error',Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(raw)) as photo:
            if photo.format not in ('JPEG','PNG','WEBP','HEIF','HEIC'):
                raise ValueError('Choose a JPEG, PNG, WebP or HEIC photo.')
            photo.load()
            oriented=ImageOps.exif_transpose(photo)
            if 'A' in oriented.getbands():
                image=Image.new('RGB',oriented.size,'white');image.paste(oriented,mask=oriented.getchannel('A'))
            else:
                image=oriented.convert('RGB')
            image.thumbnail((1800,1800))
            output=io.BytesIO();image.save(output,format='JPEG',quality=86)
            return output.getvalue()


def prepare(photos):
    if not isinstance(photos,(list,tuple)) or len(photos)>MAX_PHOTOS:
        raise ValueError('Attach up to four photos.')
    if any(not isinstance(raw,bytes) or not raw for raw in photos) or sum(map(len,photos))>MAX_BYTES:
        raise ValueError('Choose photos totaling less than 12 MB.')
    if not photos:return []
    local=Path(__file__).resolve().parent/'.inbody-venv/bin/python'
    python=os.environ.get('HABITLY_IMAGE_PYTHON') or (str(local) if local.is_file() else sys.executable)
    images=[]
    for raw in photos:
        try:
            result=subprocess.run([python,str(Path(__file__).resolve()),'--normalize'],input=raw,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=25)
        except (OSError,subprocess.TimeoutExpired):
            raise ValueError('Photo processing failed. Try a smaller photo.') from None
        if result.returncode or not result.stdout.startswith(b'\xff\xd8'):
            raise ValueError('This photo could not be read. Choose a JPEG, PNG, WebP or HEIC image.')
        images.append(result.stdout)
    return images


def parse(body,content_type):
    from email.parser import BytesParser
    from email.policy import default
    message=BytesParser(policy=default).parsebytes(('Content-Type: '+content_type+'\r\nMIME-Version: 1.0\r\n\r\n').encode()+body)
    if not message.is_multipart():raise ValueError('Invalid photo upload.')
    data={};photos=[]
    for part in message.iter_parts():
        name=part.get_param('name',header='content-disposition')
        raw=part.get_payload(decode=True) or b''
        if name in ('photos','photos[]','photo'):
            if not part.get_content_type().startswith('image/'):raise ValueError('Attach image files only.')
            photos.append(raw)
            if len(photos)>MAX_PHOTOS:raise ValueError('Attach up to four photos.')
        elif name in ('conversation_id','client_id','message'):
            if name in data or len(raw)>25000:raise ValueError('Invalid chat fields.')
            data[name]=raw.decode('utf-8')
        else:raise ValueError('Unsupported chat attachment.')
    return data,photos

if __name__=='__main__':
    try:
        raw=sys.stdin.buffer.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:raise ValueError('Too large')
        sys.stdout.buffer.write(normalize(raw))
    except Exception:
        sys.exit(1)
