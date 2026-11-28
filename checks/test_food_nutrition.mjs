/** Deterministic nutrition tests: fictional USDA fixtures, no network or health records. */
import assert from 'node:assert/strict';
import {mkdtemp,rm,mkdir,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {dirname,resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const upstream=resolve(root,'integrations/nutri-mcp/upstream');
const temp=await mkdtemp(resolve(tmpdir(),'habitly-food-check-'));
Object.assign(process.env,{USDA_API_KEY:'FICTIONAL_TEST_KEY',LOG_LEVEL:'error',LOG_FILE:resolve(temp,'test.log'),TRANSPORT:'stdio'});
delete process.env.NUTRITIONIX_APP_ID;delete process.env.NUTRITIONIX_APP_KEY;
const load=relative=>import(pathToFileURL(resolve(upstream,relative)).href);
const {usdaMacros,recipeTotals,registerHabitlyFoods}=await load('dist/habitly-foods.js');
const {McpServer}=await load('node_modules/@modelcontextprotocol/sdk/dist/esm/server/mcp.js');
const {Client}=await load('node_modules/@modelcontextprotocol/sdk/dist/esm/client/index.js');
const {InMemoryTransport}=await load('node_modules/@modelcontextprotocol/sdk/dist/esm/inMemory.js');
const fields=['calories_kcal','carbs_g','protein_g','fat_g','fiber_g'];
const values={calories_kcal:130,carbs_g:28,protein_g:2.7,fat_g:.3,fiber_g:.4};
const ids=[1008,1005,1003,1004,1079];
const nested=(macro=values)=>({description:'Fictional rice, cooked',foodNutrients:fields.map((name,i)=>({nutrient:{id:ids[i],unitName:i?'g':'kcal'},amount:macro[name]}))});
let mode='normal',calls=[],peak=0,active=0;
const originalFetch=globalThis.fetch;
globalThis.fetch=async input=>{
 const url=new URL(String(input));calls.push(url);
 if(url.hostname==='world.openfoodfacts.org'){
  const code=url.pathname.split('/').at(-1);
  if(mode==='off-missing')return Response.json({status:0});
  return Response.json({status:1,product:{code,product_name:'Fictional scanned food',brands:'Fixture',nutriments:mode==='off-partial'?{'energy-kcal_100g':0}:{'energy-kcal_100g':200,carbohydrates_100g:30,proteins_100g:5,fat_100g:7,fiber_100g:2}}});
 }
 assert.equal(url.hostname,'api.nal.usda.gov','Unexpected external request');
 assert.equal(url.searchParams.get('api_key'),'FICTIONAL_TEST_KEY','Fixture must never use a real API key');
 if(mode==='rate')return new Response('{}',{status:429});
 if(mode==='missing')return new Response('{}',{status:404});
 if(mode==='malformed')return new Response('not JSON',{status:200});
 if(url.pathname.endsWith('/foods/search'))return Response.json({foods:mode==='mixed-search'?[{fdcId:9200,description:'Fictional branded rice',dataType:'Branded'},{fdcId:9201,description:'Fictional cooked rice foundation',dataType:'Foundation'},{fdcId:9202,description:'Fictional cooked rice legacy',dataType:'SR Legacy'},{fdcId:9203,description:'Fictional cooked rice survey',dataType:'Survey (FNDDS)'},{fdcId:9204,description:'Fictional experimental rice',dataType:'Experimental'}]:[{fdcId:9101,description:'Fictional rice, cooked',dataType:'SR Legacy'}]});
 if(mode==='slow'){active++;peak=Math.max(peak,active);await new Promise(r=>setTimeout(r,15));active--;}
 return Response.json(nested());
};
const results=[];
async function check(name,fn){try{await fn();results.push({name,status:'passed'});}catch(e){results.push({name,status:'failed',error:e.message});}console.log(JSON.stringify(results.at(-1)));}
const server=new McpServer({name:'habitly-food-test',version:'1'});registerHabitlyFoods(server);
const client=new Client({name:'habitly-test-client',version:'1'});
const [left,right]=InMemoryTransport.createLinkedPair();await Promise.all([server.connect(left),client.connect(right)]);
const call=async(name,args)=>{const response=await client.callTool({name,arguments:args});return {...response,data:response.content?.[0]?.text?JSON.parse(response.content[0].text):null};};
async function rejected(name,args){const count=calls.length;let failed=false;try{const response=await call(name,args);failed=!!response.isError;}catch{failed=true;}assert.ok(failed,'Invalid input was accepted');assert.equal(calls.length,count,'Invalid input reached provider');}
try{
 await check('food01 nested USDA detail nutrients map with explicit units',()=>assert.deepEqual(usdaMacros(nested()),values));
 await check('food02 flat USDA search nutrients map with explicit units',()=>assert.deepEqual(usdaMacros({foodNutrients:fields.map((name,i)=>({nutrientId:ids[i],unitName:i?'G':'KCAL',value:values[name]}))}),values));
 await check('food03 absent nutrients stay null rather than zero',()=>assert.deepEqual(usdaMacros({}),Object.fromEntries(fields.map(f=>[f,null]))));
 await check('food04 zero grams and calories remain known zero values',()=>assert.deepEqual(usdaMacros(nested(Object.fromEntries(fields.map(f=>[f,0])))),Object.fromEntries(fields.map(f=>[f,0]))));
 await check('food05 wrong kcal and gram units are not silently converted',()=>{const food=nested();food.foodNutrients[0].nutrient.unitName='kJ';food.foodNutrients[1].nutrient.unitName='mg';const out=usdaMacros(food);assert.equal(out.calories_kcal,null);assert.equal(out.carbs_g,null);});
 await check('food06 negative nonnumeric and nonfinite nutrients become unknown',()=>{for(const value of [-1,'20',Infinity,NaN])assert.equal(usdaMacros(nested({...values,carbs_g:value})).carbs_g,null);});
 await check('food07 alternative USDA kcal IDs supported',()=>{const food=nested();food.foodNutrients[0].nutrient.id=2048;assert.equal(usdaMacros(food).calories_kcal,130);});
 await check('food08 edible grams scale per100g totals exactly',()=>{const out=recipeTotals([{macros:values,grams:250}],1);assert.equal(out.total.calories_kcal,325);assert.equal(out.total.carbs_g,70);assert.equal(out.total_weight_g,250);assert.deepEqual(out.per_100g,values);});
 await check('food09 recipe totals and per serving divide actual combined ingredients',()=>{const out=recipeTotals([{macros:values,grams:200},{macros:values,grams:100}],3);assert.equal(out.total.calories_kcal,390);assert.equal(out.per_serving.calories_kcal,130);assert.equal(out.per_serving.carbs_g,28);assert.equal(out.complete,true);});
 await check('food10 missing one ingredient nutrient propagates uncertainty',()=>{const out=recipeTotals([{macros:values,grams:100},{macros:{...values,fiber_g:null},grams:100}],2);assert.equal(out.total.fiber_g,null);assert.equal(out.per_serving.fiber_g,null);assert.equal(out.per_100g.fiber_g,null);assert.equal(out.total.carbs_g,56);assert.equal(out.complete,false);});
 await check('food11 MCP lists ordinary food and scanned product tools',async()=>{const out=await client.listTools();assert.deepEqual(out.tools.map(t=>t.name).sort(),['analyzeRecipe','getFoodNutrition','lookupProductBarcode','searchFoods']);});
 await check('food12 cooked food search forwards preparation with overfetch and no rejected dataType filter',async()=>{const out=await call('searchFoods',{query:'rice cooked',limit:3});assert.ok(!out.isError);assert.equal(out.data.items[0].name,'Fictional rice, cooked');const request=calls.at(-1);assert.equal(request.searchParams.get('query'),'rice cooked');assert.equal(request.searchParams.get('pageSize'),'12');assert.equal(request.searchParams.has('dataType'),false);});
 await check('food13 MCP food lookup declares per100g basis and canonical units',async()=>{const out=await call('getFoodNutrition',{source:'usda',id:'9101'});assert.ok(!out.isError);assert.equal(out.data.basis,'per_100_g');assert.deepEqual(out.data.macros,values);});
 await check('food14 MCP recipe uses selected IDs actual grams and servings',async()=>{const out=await call('analyzeRecipe',{ingredients:[{source:'usda',id:'9101',grams:250},{source:'usda',id:'9102',grams:50}],servings:2});assert.ok(!out.isError);assert.equal(out.data.total_weight_g,300);assert.equal(out.data.total.calories_kcal,390);assert.equal(out.data.per_serving.calories_kcal,195);assert.equal(out.data.per_100g.calories_kcal,130);});
 await check('food15 food cache avoids repeated remote lookup',async()=>{const count=calls.length;await call('getFoodNutrition',{source:'usda',id:'9101'});assert.equal(calls.length,count);});
 await check('food16 malformed ID rejected before provider request',async()=>{const count=calls.length;const out=await call('getFoodNutrition',{source:'usda',id:'../../fake'});assert.equal(out.isError,true);assert.match(out.data.error,/valid food ID/);assert.equal(calls.length,count);});
 await check('food17 unknown provider rejected by MCP schema',()=>rejected('getFoodNutrition',{source:'fake',id:'9101'}));
 await check('food18 empty recipe rejected by MCP schema',()=>rejected('analyzeRecipe',{ingredients:[],servings:1}));
 await check('food19 zero negative and overlimit grams rejected',async()=>{for(const grams of [0,-1,10001])await rejected('analyzeRecipe',{ingredients:[{source:'usda',id:'9101',grams}],servings:1});});
 await check('food20 zero negative and overlimit servings rejected',async()=>{for(const servings of [0,-1,101])await rejected('analyzeRecipe',{ingredients:[{source:'usda',id:'9101',grams:100}],servings});});
 await check('food21 too many ingredients rejected before request',()=>rejected('analyzeRecipe',{ingredients:Array.from({length:21},()=>({source:'usda',id:'9101',grams:1})),servings:1}));
 await check('food22 search empty query and oversized limit rejected',async()=>{await rejected('searchFoods',{query:'',limit:1});await rejected('searchFoods',{query:'cooked rice',limit:9});});
 await check('food23 USDA missing key gives actionable error without request',async()=>{delete process.env.USDA_API_KEY;const count=calls.length;try{const out=await call('getFoodNutrition',{source:'usda',id:'9991'});assert.equal(out.isError,true);assert.match(out.data.error,/USDA_API_KEY/);assert.equal(calls.length,count);}finally{process.env.USDA_API_KEY='FICTIONAL_TEST_KEY';}});
 await check('food24 rate limiting remains explicit failure',async()=>{mode='rate';try{const out=await call('getFoodNutrition',{source:'usda',id:'9992'});assert.equal(out.isError,true);assert.match(out.data.error,/rate limit/);}finally{mode='normal';}});
 await check('food25 missing provider record is not zero nutrition',async()=>{mode='missing';try{const out=await call('getFoodNutrition',{source:'usda',id:'9993'});assert.equal(out.isError,true);assert.equal(out.data.macros,undefined);}finally{mode='normal';}});
 await check('food26 recipe provider requests bounded to four in flight',async()=>{mode='slow';peak=0;try{const out=await call('analyzeRecipe',{ingredients:Array.from({length:8},(_,i)=>({source:'usda',id:String(9800+i),grams:10})),servings:1});assert.ok(!out.isError);assert.ok(peak<=4);assert.ok(peak>=2);}finally{mode='normal';}});
 await check('food27 malformed provider JSON returns tool failure',async()=>{mode='malformed';try{const out=await call('getFoodNutrition',{source:'usda',id:'9994'});assert.equal(out.isError,true);}finally{mode='normal';}});
 await check('food28 generic search excludes branded and experimental foods and respects limit',async()=>{mode='mixed-search';try{const out=await call('searchFoods',{query:'cooked rice',limit:2});assert.ok(!out.isError);assert.equal(out.data.items.length,2);assert.deepEqual(out.data.items.map(f=>f.data_type),['Foundation','SR Legacy']);assert.ok(out.data.items.every(f=>!['Branded','Experimental'].includes(f.data_type)));assert.equal(calls.at(-1).searchParams.get('pageSize'),'8');}finally{mode='normal';}});
 await check('barcode01 exact EAN13 lookup returns matched food',async()=>{const out=await call('lookupProductBarcode',{barcode:'3017620422003'});assert.ok(!out.isError);assert.equal(out.data.name,'Fictional scanned food');assert.equal(out.data.id,'3017620422003');});
 await check('barcode02 scanned nutrition declares per100g basis',async()=>{const out=await call('lookupProductBarcode',{barcode:'3017620422003'});assert.equal(out.data.basis,'per_100_g');assert.equal(out.data.macros.calories_kcal,200);assert.equal(out.data.macros.carbs_g,30);});
 await check('barcode03 source is actual Open Food Facts',async()=>{const out=await call('lookupProductBarcode',{barcode:'3017620422003'});assert.equal(out.data.source,'openfoodfacts');assert.equal(out.data.url,'https://world.openfoodfacts.org/product/3017620422003');});
 await check('barcode04 leading zero UPC retained exactly',async()=>{const out=await call('lookupProductBarcode',{barcode:'036000291452'});assert.ok(!out.isError);assert.equal(out.data.id,'036000291452');assert.ok(calls.at(-1).pathname.endsWith('/036000291452'));});
 await check('barcode05 EAN8 supported',async()=>{const out=await call('lookupProductBarcode',{barcode:'96385074'});assert.ok(!out.isError);assert.equal(out.data.id,'96385074');});
 await check('barcode06 malformed code cannot trigger provider access',async()=>{await rejected('lookupProductBarcode',{barcode:'abc<script>'});await rejected('lookupProductBarcode',{barcode:'123'});});
 await check('barcode07 bad checksum fails without provider access',async()=>{const count=calls.length;const out=await call('lookupProductBarcode',{barcode:'3017620422004'});assert.equal(out.isError,true);assert.equal(calls.length,count);});
 await check('barcode08 absent product is an explicit failure',async()=>{mode='off-missing';try{const out=await call('lookupProductBarcode',{barcode:'4006381333931'});assert.equal(out.isError,true);assert.equal(out.data.macros,undefined);}finally{mode='normal';}});
 await check('barcode09 incomplete label keeps unknown nutrients null',async()=>{mode='off-partial';try{const out=await call('lookupProductBarcode',{barcode:'5901234123457'});assert.ok(!out.isError);assert.equal(out.data.macros.calories_kcal,0);assert.equal(out.data.macros.fiber_g,null);assert.equal(out.data.macros.protein_g,null);}finally{mode='normal';}});
 await check('barcode10 repeat exact lookup uses cache',async()=>{const count=calls.length;await call('lookupProductBarcode',{barcode:'3017620422003'});assert.equal(calls.length,count);});
}finally{await client.close();await server.close();globalThis.fetch=originalFetch;await rm(temp,{recursive:true,force:true});}
const outdir=resolve(root,'.impeccable/review/nutrition');await mkdir(outdir,{recursive:true});await writeFile(resolve(outdir,'food-results.json'),JSON.stringify(results,null,2));
console.log(JSON.stringify({passed:results.filter(r=>r.status==='passed').length,failed:results.filter(r=>r.status==='failed').length}));
process.exitCode=results.some(r=>r.status==='failed')?1:0;
