/** Habitly's quantity-aware food/recipe adapter; upstream aggregate tools are not used. */
import { z } from 'zod';
import type { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { getOpenFoodFactsProvider } from './providers/openfoodfacts/index.js';
type Raw = Record<string, any>;
type Macros = Record<string, number | null>;
const sourceSchema=z.enum(['usda','openfoodfacts']);
const foodSchema=z.object({source:sourceSchema,id:z.string().min(1).max(40)});
const ingredientSchema=foodSchema.extend({grams:z.number().finite().positive().max(10000)});
const fields=['calories_kcal','carbs_g','protein_g','fat_g','fiber_g'];
const cache=new Map<string,Raw>();
async function usda(path:string,query:Record<string,string>={}):Promise<Raw>{
 const key=process.env['USDA_API_KEY'];if(!key)throw Error('USDA_API_KEY is not configured. Add a free USDA key in .env for generic food lookup.');
 const url=new URL('https://api.nal.usda.gov/fdc/v1/'+path);url.searchParams.set('api_key',key);
 for(const [name,value] of Object.entries(query))url.searchParams.set(name,value);
 const response=await fetch(url,{headers:{'User-Agent':'Habitly/1.0 (food nutrition lookup)','Accept':'application/json'},signal:AbortSignal.timeout(8000)});
 if(!response.ok)throw Error(response.status===429?'USDA rate limit reached; retry later.':'USDA lookup unavailable (HTTP '+response.status+').');
 return await response.json() as Raw;
}
function amount(value:unknown):number|null{return typeof value==='number'&&Number.isFinite(value)&&value>=0?value:null;}
export function usdaMacros(food:Raw):Macros{
 const nutrients=Array.isArray(food['foodNutrients'])?food['foodNutrients']:[];
 const read=(ids:number[],unit:string):number|null=>{for(const id of ids){const n=nutrients.find((item:Raw)=>(item['nutrient']?.['id']??item['nutrientId'])===id);if(n){const u=String(n['nutrient']?.['unitName']??n['unitName']??'').toLowerCase();if(u===unit)return amount(n['amount']??n['value']);}}return null;};
 return {calories_kcal:read([1008,2047,2048],'kcal'),carbs_g:read([1005],'g'),protein_g:read([1003],'g'),fat_g:read([1004],'g'),fiber_g:read([1079],'g')};
}
export function recipeTotals(foods:{macros:Macros,grams:number}[],servings:number):Raw{
 const total:Macros={};for(const field of fields){total[field]=foods.every(food=>food.macros[field]!=null)?Math.round(foods.reduce((sum,food)=>sum+food.macros[field]!*food.grams/100,0)*100)/100:null;}
 const perServing:Macros={};for(const field of fields)perServing[field]=total[field]==null?null:Math.round(total[field]!/servings*100)/100;
 const grams=foods.reduce((sum,food)=>sum+food.grams,0);const per100g:Macros={};for(const field of fields)per100g[field]=total[field]==null?null:Math.round(total[field]!/grams*100*100)/100;
 return {weight_basis:"sum of entered ingredient grams; cooking yield is not modeled",total_weight_g:grams,servings,total,per_serving:perServing,per_100g:per100g,complete:fields.every(field=>total[field]!=null)};
}
async function foodNutrition(source:'usda'|'openfoodfacts',id:string):Promise<Raw>{
 if(!/^\d{1,14}$/.test(id))throw Error('Select a valid food ID from searchFoods results.');
 const cacheKey=source+':'+id;const cached=cache.get(cacheKey);if(cached&&Date.now()-cached['cached_at']<3600000)return cached;
 let result:Raw;
 if(source==='usda'){
  const food=await usda('food/'+id);result={source,id,name:food['description'],basis:'per_100_g',macros:usdaMacros(food),url:'https://fdc.nal.usda.gov/food-details/'+id+'/nutrients'};
 }else{
  const food=await getOpenFoodFactsProvider().getProductByBarcode(id);if(!food)throw Error('Food not found.');
  const ids:Record<string,string>={calories_kcal:'energy_kcal',carbs_g:'carbohydrates',protein_g:'protein',fat_g:'fat',fiber_g:'fiber'};const macros:Macros={};
  for(const field of fields)macros[field]=amount(food.nutrients.find(n=>n.id===ids[field])?.per100g);
  result={source,id,name:food.name,basis:'per_100_g',macros,url:'https://world.openfoodfacts.org/product/'+id};
 }
 if(cache.size>=100)cache.delete(cache.keys().next().value!);cache.set(cacheKey,{...result,cached_at:Date.now()});return result;
}
export function registerHabitlyFoods(server:McpServer):void{
 const reply=(data:unknown)=>({content:[{type:'text' as const,text:JSON.stringify(data)}]});
 const failure=(error:unknown)=>({isError:true,...reply({error:error instanceof Error?error.message:'Food lookup unavailable.'})});
 server.tool('lookupProductBarcode','Look up the exact scanned packaged product in Open Food Facts. Returns per100g macros, not a meal portion.',{barcode:z.string().regex(/^(?:\d{8}|\d{12}|\d{13})$/)},async({barcode})=>{try{return reply(await foodNutrition('openfoodfacts',barcode));}catch(error){return failure(error);}});
 server.tool('searchFoods','Search ordinary foods or recipe ingredients by name; match cooked/raw preparation before selecting. USDA when configured, otherwise packaged-food search.',{query:z.string().min(1).max(120),limit:z.number().int().min(1).max(8).default(5)},async({query,limit})=>{
  try{
   if(process.env['USDA_API_KEY']){const data=await usda('foods/search',{query,pageSize:String(limit*4)});return reply({source:'usda',items:(data['foods']??[]).filter((f:Raw)=>['Foundation','SR Legacy','Survey (FNDDS)'].includes(f['dataType'])).slice(0,limit).map((f:Raw)=>({id:String(f['fdcId']),source:'usda',name:f['description'],data_type:f['dataType']})),demo_access:process.env['USDA_API_KEY']==='DEMO_KEY'});}
   const data=await getOpenFoodFactsProvider().searchProducts({query},{page:1,pageSize:limit});return reply({source:'openfoodfacts',limitation:'Packaged foods only; configure USDA_API_KEY for generic cooked/raw foods.',items:data.items.map(f=>({source:'openfoodfacts',id:f.barcode,name:f.name,brand:f.brand}))});
  }catch(error){return failure(error);}
 });
 server.tool('getFoodNutrition','Get verified per-100-g macros for a food selected from searchFoods. Missing nutrients remain null.',foodSchema.shape,async({source,id})=>{try{return reply(await foodNutrition(source,id));}catch(error){return failure(error);}});
 server.tool('analyzeRecipe','Calculate meal or recipe macros using selected food IDs and actual edible grams. No guessed portions. Returns total, per serving and per100g.',{ingredients:z.array(ingredientSchema).min(1).max(20),servings:z.number().finite().positive().max(100).default(1)},async({ingredients,servings})=>{
  try{const foods:{macros:Macros,grams:number,name:string,source:string,id:string}[]=[];for(let i=0;i<ingredients.length;i+=4){foods.push(...await Promise.all(ingredients.slice(i,i+4).map(async ingredient=>{const f=await foodNutrition(ingredient.source,ingredient.id);return {macros:f['macros'],grams:ingredient.grams,name:f['name'],source:ingredient.source,id:ingredient.id};})));}return reply({...recipeTotals(foods,servings),ingredients:foods});}catch(error){return failure(error);}
 });
}
