"""Optional real Antigravity image+barcode smoke test; isolated chat state, no health writes."""
import json
from pathlib import Path
import sys
import tempfile
import uuid
from unittest.mock import patch
from PIL import Image,ImageDraw,ImageFont
import io
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import chat_engine as chat

def job(ident):
 with chat.connect() as db:return dict(db.execute('SELECT * FROM chat_jobs WHERE id=?',(ident,)).fetchone())
with tempfile.TemporaryDirectory(prefix='habitly-chat-visual-check-') as folder,patch.object(chat,'STATE',Path(folder)),patch.object(chat,'snapshot',return_value={}),patch.object(chat,'api',side_effect=AssertionError('This check must not change health records.')):
 image=Image.new('RGB',(1000,450),'white');draw=ImageDraw.Draw(image)
 font=ImageFont.truetype(str(ROOT/'public/fonts/dm-sans.ttf'),62)
 draw.text((45,70),'FICTIONAL IMAGE TEST',font=font,fill='black')
 draw.text((45,230),'POMEGRANATE',font=font,fill='black')
 raw=io.BytesIO();image.save(raw,format='PNG')
 ident=chat.submit(str(uuid.uuid4()),str(uuid.uuid4()),'Read the large word in the attached image below FICTIONAL IMAGE TEST. Reply with that word only. This is a file-viewing check; do not change or log anything.',photos=[raw.getvalue()])
 chat.process(job(ident));result=job(ident)
 assert result['status']=='done' and 'POMEGRANATE' in result['reply'].upper(),result['reply']
 assert json.loads(result['changes'])==[]
 print('PASS Real Antigravity received and read normalized chat photo; no health changes.')
 ident=chat.submit(str(uuid.uuid4()),str(uuid.uuid4()),'Tell me about this product.\nScanned product barcode: 3017620422003')
 chat.process(job(ident));result=job(ident)
 assert result['status']=='done' and ('nutella' in result['reply'].lower() or 'ferrero' in result['reply'].lower()),result['reply']
 assert json.loads(result['changes'])==[]
 print('PASS Real Antigravity recognized scanned product through Nutri-MCP; no health changes.')
