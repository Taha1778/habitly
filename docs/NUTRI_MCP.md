# Meal nutrition with Nutri-MCP and Antigravity

Habitly uses Nutri-MCP for **normal meal descriptions, food photos, ingredients and recipes**. Antigravity identifies foods from the attached input, looks up matching nutrition records, and scales macros to the actual or estimated portion. Chat also supports exact scanned-product lookups.

The skill is `.agents/skills/nutri-mcp/SKILL.md`, also installed in Antigravity's global skills directory. Meal analysis and chat receive its instructions explicitly in their temporary workspaces; they do not depend on slash-command expansion. Existing validated Habitly actions save records. The MCP tools do not write the health database.

## Tools

- `searchFoods`: food-name search, preferring USDA generic Foundation, SR Legacy and FNDDS records. Preparation words such as cooked/raw remain in the query.
- `getFoodNutrition`: returns a selected food's verified **per-100-g** energy, carbohydrate, protein, fat and fiber, with source and lookup ID.
- `analyzeRecipe`: deterministic totals for selected ingredients, edible gram quantities and serving count. Returns whole-meal, per-serving and per-100-g macros. Missing nutrients remain unknown, not zero.

Photos do not establish exact ingredients or weight. Antigravity keeps those assumptions and uncertainty visible. Recipe weights are the sum of entered ingredient weights, not a model of cooking water gain/loss. Use matching cooked-food records or the measured final yield when calculating a cooked recipe's density.

`lookupProductBarcode` additionally supports exact scanned-product queries from Chat. It returns verified Open Food Facts macros per 100 g, preserving the original digits. See [Chat capture](CHAT_CAPTURE.md).

## Source and modifications

The included MIT-licensed source is [charliezstong/nutri-mcp](https://github.com/charliezstong/nutri-mcp), pinned to commit `461c03f05bcd641071e742a76d9ce4c97bebcbdc`. At setup the advertised npm package returned 404, so Habitly builds from this source and its dependency lockfile. `integrations/nutri-mcp/SOURCE.json` records provenance.

Habitly adds `src/habitly-foods.ts` and registers its food tools. This adapter parses real nested USDA nutrient responses, validates units, scales portions and limits recipe requests to four in flight. Original upstream tool implementations are retained but not enabled for the agent. They have inconsistent portion bases and micronutrient conversions; the upstream recipe suggestions are static. Nutritionix is not enabled pending provider validation.

## Credentials

USDA's API requires a key. Get a free personal key from the [official USDA signup page](https://fdc.nal.usda.gov/api-key-signup.html) and set `USDA_API_KEY` in the ignored `.env`. Restart workers after changing environment settings.

`DEMO_KEY` can be used for initial exploration. USDA documents limits of 30 requests/hour and 50/day per IP for demo access. The shared trial key reached its limit during initial setup; a private USDA key was then configured and successfully tested for normal food search and recipe calculation. Demo access is unsuitable for regular meal analysis. Rate-limit failures are returned explicitly. [USDA API guide](https://fdc.nal.usda.gov/api-guide/).

Without a USDA key, the tool can search Open Food Facts by food name. Those are packaged-product matches, with a clear limitation message, and may not represent generic cooked ingredients. The agent must not claim those matches are USDA results. Any model estimate after a lookup failure must be labeled accordingly.

No provider keys are included in source or images. Nutritionix placeholders are reserved for later configuration and validation; adding those keys does not enable its upstream aggregate tools.

## Local build

Requires Node 20+ and Python 3:

```sh
cd integrations/nutri-mcp/upstream
npm ci --ignore-scripts --no-audit --no-fund
npm run build
```

From the project root:

```sh
agy mcp add nutri-mcp python3 "$PWD/automation/nutri_mcp_launcher.py"
```

Set the entry's `enabledTools` to `["searchFoods", "getFoodNutrition", "analyzeRecipe", "lookupProductBarcode"]` in `~/.gemini/config/mcp_config.json`. Habitly creates an equivalent workspace config for each nutrition job, with eager schemas and exact permission rules. These tools are allowed; commands, file writes, general browsing and other configured MCP servers stay denied. Non-nutrition jobs retain the original MCP denial.

For other Antigravity sessions, copy `.agents/skills/nutri-mcp` into `~/.gemini/config/skills/nutri-mcp`. Set `HABITLY_NUTRI_MCP_ENABLED=1`. Optional local paths are `HABITLY_NUTRI_MCP_DIR`, `HABITLY_NODE_BIN` and `HABITLY_NUTRI_SKILL_PATH`; actual machine paths belong in `.env`.

Docker compiles the source, includes Node and injects credentials only at runtime. Nutrition jobs create configuration using container paths. The existing AI executable and authentication are still supplied separately.

Food names, selected food IDs and quantities are sent to food providers. Antigravity reads attached photos; only identified food names and selected quantities go to food providers, and the skill excludes glucose, doses, body metrics, identity and complete chat histories from food queries. Upstream file logs are discarded.
