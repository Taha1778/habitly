# Nutrition integration verification

- Skill frontmatter and structure validation passed.
- `python3 checks/test_nutri_mcp.py`: **13/13** isolated runner, permissions, environment and launcher checks passed.
- `node checks/test_food_nutrition.mjs`: **28/28** deterministic adapter/MCP protocol checks passed, using fictional food responses and an in-memory MCP transport. Covers all three tools, nutrient units, unknown values, ingredient scaling, servings, schema limits, generic food filtering, provider failures and bounded concurrency.
- Included TypeScript source builds successfully with the dependency lockfile.
- A real Antigravity CLI call interpreted **“150 g cooked white rice”**, called `searchFoods`, `getFoodNutrition` and `analyzeRecipe`, and returned a USDA match (food ID 2708408, cooked rice without added fat) with **193.5 kcal for 150 g**. The stream trace contained all three MCP tool calls. This ordinary-meal scenario also passed again with the private USDA key after it was configured. This verifies the ordinary-food flow; it is not a saved personal meal.
- No personal meal, glucose or body records were changed by these checks.

## Provider availability

The USDA public demo key succeeded during an initial real agent check, then reached its shared rate limit. A private USDA API key was subsequently configured in `.env`; all three tools succeeded in a real food-name search, nutrient retrieval and 150 g meal calculation. Rate-limit responses are explicit failures, not zero or fabricated nutrition. Regular use requires a free personal USDA API key in the ignored `.env`. Nutritionix is not enabled. Open Food Facts is a limited packaged-food-name fallback when USDA is unconfigured.

## Scope

The tests do not establish exact food recognition or portion weight from a photo. The existing image-analysis path supplies candidate foods and uncertainty; nutrition tools supply reference macros and deterministic arithmetic. Cooking yield, hidden ingredients and actual weighed portions require suitable user input. Live USDA calls with a personal key passed. Authenticated Antigravity inference inside Docker was not run; the Docker image built successfully and its 18 container regression checks passed.
