"""Chat photo decoder/storage and isolated HTTP checks; no real records or AI calls.
Run with .inbody-venv/bin/python (Pillow and HEIF support installed).
"""
import io,json,os,sys,tempfile,threading,unittest,uuid,http.client,subprocess,sqlite3
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from PIL import Image
import chat_media as media
import chat_engine as engine
import server

def picture(fmt='JPEG',size=(64,48),exif=False):
 image=Image.new('RGB',size,(70,150,110));buffer=io.BytesIO();options={}
 if exif:
  metadata=Image.Exif();metadata[315]='Fictional private photographer';metadata[270]='Fictional private description';metadata[274]=6;options['exif']=metadata
 image.save(buffer,format=fmt,**options);return buffer.getvalue()
JPEG=picture(exif=True);PNG=picture('PNG')
def multipart(fields,photos=(),mime='image/jpeg',photo_name='photo',duplicate=None):
 boundary='habitly-test-boundary';parts=[]
 for key,value in fields.items():
  parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'.encode()+str(value).encode()+b'\r\n')
 if duplicate:
  parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{duplicate}"\r\n\r\nduplicate\r\n'.encode())
 for raw in photos:
  parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{photo_name}"; filename="private-original-camera-name.jpg"\r\nContent-Type: {mime}\r\n\r\n'.encode()+raw+b'\r\n')
 parts.append(f'--{boundary}--\r\n'.encode());return b''.join(parts),'multipart/form-data; boundary='+boundary
class Isolated(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.state=Path(self.temp.name);self.state_patch=patch.object(engine,'STATE',self.state);self.state_patch.start();self.conversation=str(uuid.uuid4());self.client_id=str(uuid.uuid4())
 def tearDown(self):self.state_patch.stop();self.temp.cleanup()
 def submit(self,text='',photos=(JPEG,)):
  return engine.submit(self.conversation,self.client_id,text,photos=photos)
class Storage(Isolated):
 def test_storage01_valid_jpeg_normalizes_and_strips_exif(self):
  output=media.prepare([JPEG])[0]
  with Image.open(io.BytesIO(output)) as image:self.assertEqual(image.format,'JPEG');self.assertEqual(image.mode,'RGB');self.assertEqual(len(image.getexif()),0)
  self.assertNotIn(b'Fictional private',output)
 def test_storage02_png_normalizes_to_jpeg(self):self.assertTrue(media.prepare([PNG])[0].startswith(b'\xff\xd8'))
 def test_storage03_large_image_resizes_longest_edge(self):
  output=media.prepare([picture(size=(2200,1000))])[0]
  with Image.open(io.BytesIO(output)) as image:self.assertEqual(max(image.size),1800)
 def test_storage04_exif_orientation_applied_before_stripping(self):
  with Image.open(io.BytesIO(media.prepare([JPEG])[0])) as image:self.assertEqual(image.size,(48,64))
 def test_storage05_unsupported_gif_is_rejected(self):
  with self.assertRaises(ValueError):media.prepare([picture('GIF')])
 def test_storage06_spoofed_image_bytes_are_rejected(self):
  with self.assertRaises(ValueError):media.prepare([b'not an image'])
 def test_storage07_empty_nonbytes_and_nonlist_rejected(self):
  for bad in [[b''],['not bytes'],{'image':JPEG}]:
   with self.assertRaises(ValueError):media.prepare(bad)
 def test_storage08_more_than_four_photos_rejected(self):
  with self.assertRaises(ValueError):media.prepare([JPEG]*5)
 def test_storage09_combined_byte_limit_checked_before_decoder(self):
  with patch.object(media.subprocess,'run') as decode:
   with self.assertRaises(ValueError):media.prepare([b'x'*(media.MAX_BYTES+1)])
   decode.assert_not_called()
 def test_storage10_photo_storage_private_and_uuid_named(self):
  job=self.submit();photos=engine.photo_list(job);self.assertEqual(len(photos),1);photo=engine.photo_path(photos[0]['id']);self.assertEqual(photo.stat().st_mode&0o777,0o600);self.assertEqual(photo.parent.stat().st_mode&0o777,0o700);self.assertEqual(photo.stem,str(uuid.UUID(photo.stem)))
 def test_storage11_deduplicated_retry_does_not_decode_or_duplicate_photo(self):
  job=self.submit()
  with patch.object(media,'prepare',side_effect=AssertionError('Should not re-decode')):same=self.submit(photos=(b'invalid replacement',))
  self.assertEqual(job,same);self.assertEqual(len(engine.photo_list(job)),1)
 def test_storage12_decoder_timeout_is_actionable_and_no_job_saved(self):
  with patch.object(media.subprocess,'run',side_effect=subprocess.TimeoutExpired('test',25)):
   with self.assertRaisesRegex(ValueError,'smaller photo'):self.submit()
  self.assertEqual(engine.history(self.conversation),[])
 def test_storage13_photo_only_prompt_does_not_authorize_auto_logging(self):
  job=self.submit();captured=[]
  def fake(prompt,schema,photos=(),**kwargs):
   captured.append((prompt,photos,kwargs));return {'reply':'This looks like food; confirm the ingredients and quantity.','queries':[],'actions':[]}
  with engine.connect() as db:record=dict(db.execute('SELECT * FROM chat_jobs WHERE id=?',(job,)).fetchone())
  with patch.object(engine,'snapshot',return_value={}),patch.object(engine,'run_antigravity',side_effect=fake),patch.object(engine,'apply',side_effect=AssertionError('No meal should be saved')):engine.process(record)
  self.assertEqual(len(captured[0][1]),1);self.assertTrue(captured[0][1][0].is_file());self.assertEqual(captured[0][2]['nutrition'],True);self.assertIn('photo alone',captured[0][0]);self.assertNotIn('private-original-camera-name',captured[0][0]);message=engine.history(self.conversation)[0];self.assertEqual(message['status'],'done');self.assertEqual(message['changes'],[])
 def test_storage14_text_only_submission_remains_compatible(self):
  job=self.submit(text='Hello Antigravity',photos=());message=engine.history(self.conversation)[0];self.assertEqual(message['id'],job);self.assertEqual(message['message'],'Hello Antigravity');self.assertEqual(message['photos'],[])
 def test_storage15_missing_or_unregistered_photo_is_not_readable(self):
  with self.assertRaises((ValueError,FileNotFoundError)):engine.photo_path('../chat.sqlite3')
  unknown=str(uuid.uuid4());folder=self.state/'chat-photos';folder.mkdir();(folder/(unknown+'.jpg')).write_bytes(JPEG)
  with self.assertRaises(FileNotFoundError):engine.photo_path(unknown)
 def test_storage16_webp_normalizes_to_jpeg(self):self.assertTrue(media.prepare([picture('WEBP')])[0].startswith(b'\xff\xd8'))
 def test_storage17_heif_normalizes_to_jpeg(self):
  import pillow_heif
  pillow_heif.register_heif_opener()
  self.assertTrue(media.prepare([picture('HEIF')])[0].startswith(b'\xff\xd8'))
 def test_storage18_four_photos_are_accepted(self):self.assertEqual(len(media.prepare([JPEG]*4)),4)
 def test_storage19_photo_only_drops_unrequested_model_mutation(self):
  job=self.submit()
  with engine.connect() as db:record=dict(db.execute('SELECT * FROM chat_jobs WHERE id=?',(job,)).fetchone())
  plan={'reply':'Saved the meal.','queries':[],'actions':[{'kind':'create_meal','record_id':'','changes_json':json.dumps({'description':'Unrequested fictional meal','eaten_at':'2026-01-01T12:00:00Z'})}]}
  with patch.object(engine,'snapshot',return_value={}),patch.object(engine,'run_antigravity',return_value=plan),patch.object(engine,'apply',side_effect=AssertionError('Read-only photo must not save')):engine.process(record)
  result=engine.history(self.conversation)[0];self.assertEqual(result['status'],'done');self.assertEqual(result['changes'],[]);self.assertIn('not been added',result['reply'])
  with engine.connect() as db:self.assertEqual(db.execute('SELECT mutation_started FROM chat_jobs WHERE id=?',(job,)).fetchone()[0],0)
 def test_storage20_explicit_photo_logging_can_apply_requested_action(self):
  job=self.submit(text='Log this food as a meal, 100 g.')
  with engine.connect() as db:record=dict(db.execute('SELECT * FROM chat_jobs WHERE id=?',(job,)).fetchone())
  plan={'reply':'Saved the meal.','queries':[],'actions':[{'kind':'create_meal','record_id':'','changes_json':json.dumps({'description':'Requested fictional food','eaten_at':'2026-01-01T12:00:00Z','total_weight_g':100})}]}
  with patch.object(engine,'snapshot',return_value={}),patch.object(engine,'run_antigravity',return_value=plan),patch.object(engine,'apply',return_value={'label':'Meal added','kind':'create_meal','record_id':str(uuid.uuid4())}) as apply:engine.process(record)
  apply.assert_called_once();self.assertEqual(engine.history(self.conversation)[0]['status'],'done')
 def test_storage21_default_barcode_question_is_read_only(self):
  job=self.submit(text='Tell me about this product. Scanned product barcode: 0123456789012',photos=())
  with engine.connect() as db:record=dict(db.execute('SELECT * FROM chat_jobs WHERE id=?',(job,)).fetchone())
  self.assertEqual(record['read_only'],1)
 def test_storage22_second_photo_write_failure_cleans_files_and_transaction(self):
  real_fdopen=os.fdopen;writes=[]
  class Writer:
   def __init__(self,output):self.output=output
   def __enter__(self):self.output.__enter__();return self
   def __exit__(self,*args):return self.output.__exit__(*args)
   def __getattr__(self,name):return getattr(self.output,name)
   def write(self,raw):
    writes.append(True)
    if len(writes)==2:raise OSError('Fictional disk write failure')
    return self.output.write(raw)
  def faulty_open(fd,mode,*args,**kwargs):
   output=real_fdopen(fd,mode,*args,**kwargs);return Writer(output) if mode=='wb' else output
  with patch.object(engine.os,'fdopen',side_effect=faulty_open):
   with self.assertRaises(OSError):self.submit(photos=[JPEG,JPEG])
  self.assertEqual(engine.history(self.conversation),[]);self.assertEqual(list((self.state/'chat-photos').iterdir()),[])
 def test_storage23_transaction_commit_failure_cleans_photo_files(self):
  real_connect=engine.connect
  class Connection:
   def __init__(self):self.db=real_connect()
   def __getattr__(self,name):return getattr(self.db,name)
   def __enter__(self):return self
   def commit(self):
    if self.db.in_transaction:raise sqlite3.OperationalError('Fictional commit failure')
    return self.db.commit()
   def __exit__(self,kind,value,tb):
    if kind is None and self.db.in_transaction:
     self.db.rollback();raise sqlite3.OperationalError('Fictional commit failure')
    return self.db.__exit__(kind,value,tb)
  with patch.object(engine,'connect',side_effect=Connection):
   with self.assertRaises(sqlite3.OperationalError):self.submit()
  self.assertEqual(engine.history(self.conversation),[]);self.assertEqual(list((self.state/'chat-photos').iterdir()),[])
class HTTP(Isolated):
 @classmethod
 def setUpClass(cls):
  cls.http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler);cls.http.generation=1;threading.Thread(target=cls.http.serve_forever,daemon=True).start();cls.origin=f'http://127.0.0.1:{cls.http.server_port}'
 @classmethod
 def tearDownClass(cls):cls.http.shutdown();cls.http.server_close()
 def api(self,path='/api/chat',method='GET',body=None,headers=None):
  h={'Origin':self.origin,'Content-Type':'application/json',**(headers or {})};raw=body if isinstance(body,bytes) else json.dumps(body).encode() if body is not None else None
  c=http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=10);c.request(method,path,body=raw,headers=h);response=c.getresponse();out=response.read();head=dict(response.getheaders());status=response.status;c.close()
  try:out=json.loads(out)
  except ValueError:pass
  return status,out,head
 def upload(self,photos=(JPEG,),text='',**kwargs):
  fields={'conversation_id':self.conversation,'client_id':self.client_id,'message':text};body,ctype=multipart(fields,photos,**kwargs);return self.api(method='POST',body=body,headers={'Content-Type':ctype})
 def history(self):return self.api('/api/chat?conversation_id='+self.conversation)
 def test_http01_photo_only_upload_returns_queued_job(self):
  status,data,_=self.upload();self.assertEqual(status,202);self.assertTrue(uuid.UUID(data['id']));self.assertEqual(self.history()[1]['messages'][0]['status'],'queued')
 def test_http02_text_and_photo_history_contains_attachment_url(self):
  self.upload(text='What is this?');status,data,_=self.history();self.assertEqual(status,200);message=data['messages'][0];self.assertEqual(message['message'],'What is this?');self.assertEqual(len(message['photos']),1);self.assertTrue(message['photos'][0]['url'].startswith('/api/chat/photos/'));self.assertNotIn('private-original-camera-name',json.dumps(data))
 def test_http03_photo_get_is_normalized_jpeg_and_no_store(self):
  self.upload();url=self.history()[1]['messages'][0]['photos'][0]['url'];status,raw,headers=self.api(url);self.assertEqual(status,200);self.assertEqual(headers['Content-Type'],'image/jpeg');self.assertIn('no-store',headers['Cache-Control']);self.assertIn('private',headers['Cache-Control']);self.assertNotIn(b'Fictional private',raw)
 def test_http04_photo_head_has_headers_without_body(self):
  self.upload();url=self.history()[1]['messages'][0]['photos'][0]['url'];status,raw,headers=self.api(url,'HEAD');self.assertEqual(status,200);self.assertEqual(raw,b'');self.assertGreater(int(headers['Content-Length']),0)
 def test_http05_json_text_remains_compatible_and_idempotent(self):
  body={'conversation_id':self.conversation,'client_id':self.client_id,'message':'Hello'};first=self.api(method='POST',body=body);second=self.api(method='POST',body=body);self.assertEqual(first[0],202);self.assertEqual(first[1]['id'],second[1]['id']);self.assertEqual(len(self.history()[1]['messages']),1)
 def test_http06_multipart_retry_is_idempotent(self):
  first=self.upload();second=self.upload();self.assertEqual(first[1],second[1]);self.assertEqual(len(self.history()[1]['messages'][0]['photos']),1)
 def test_http07_more_than_four_photos_rejected(self):self.assertEqual(self.upload(photos=[JPEG]*5)[0],400)
 def test_http08_nonimage_attachment_mime_rejected(self):self.assertEqual(self.upload(mime='application/octet-stream')[0],400)
 def test_http09_image_mime_spoof_with_invalid_bytes_rejected(self):self.assertEqual(self.upload(photos=[b'fake image'],mime='image/jpeg')[0],400)
 def test_http10_unsupported_attachment_field_rejected(self):self.assertEqual(self.upload(photo_name='executable')[0],400)
 def test_http11_duplicate_scalar_field_rejected(self):self.assertEqual(self.upload(duplicate='message')[0],400)
 def test_http12_cross_origin_multipart_write_rejected(self):
  fields={'conversation_id':self.conversation,'client_id':self.client_id,'message':''};body,ctype=multipart(fields,[JPEG]);self.assertEqual(self.api(method='POST',body=body,headers={'Content-Type':ctype,'Origin':'https://unrelated.test'})[0],403)
 def test_http13_path_traversal_and_unknown_photo_are_404(self):
  for name in ['../chat.sqlite3','%2e%2e%2fchat.sqlite3',str(uuid.uuid4()),'not-a-uuid']:
   self.assertEqual(self.api('/api/chat/photos/'+name)[0],404)
 def test_http14_missing_boundary_and_empty_upload_are_rejected(self):
  self.assertEqual(self.api(method='POST',body=b'bad',headers={'Content-Type':'multipart/form-data'})[0],400);self.assertEqual(self.upload(photos=[])[0],400)
 def test_http15_total_upload_bound_rejected_without_decode(self):
  with patch.object(media,'prepare',side_effect=AssertionError('Oversized request must not reach decoder')):
   status,_,_=self.api(method='POST',body=b'',headers={'Content-Type':'multipart/form-data; boundary=oversized','Content-Length':str(media.MAX_BYTES+1)})
  self.assertIn(status,(400,413))
 def test_http16_invalid_conversation_and_long_message_rejected(self):
  self.assertEqual(self.api(method='POST',body={'conversation_id':'bad','client_id':self.client_id,'message':'Hi'})[0],400);self.assertEqual(self.upload(text='x'*6001)[0],400)
if __name__=='__main__':
 class Result(unittest.TextTestResult):
  outcomes=[]
  def addSuccess(self,test):super().addSuccess(test);self.outcomes.append({'name':test._testMethodName,'status':'passed'})
  def addFailure(self,test,error):super().addFailure(test,error);self.outcomes.append({'name':test._testMethodName,'status':'failed'})
  def addError(self,test,error):super().addError(test,error);self.outcomes.append({'name':test._testMethodName,'status':'failed'})
 suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(Storage),unittest.defaultTestLoader.loadTestsFromTestCase(HTTP)])
 result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(suite);output=ROOT/'.impeccable/review/chat-media';output.mkdir(parents=True,exist_ok=True);(output/'backend-results.json').write_text(json.dumps(result.outcomes,indent=2));sys.exit(0 if result.wasSuccessful() else 1)
