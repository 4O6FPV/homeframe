/**
 * The demo house's recipes and meal plan (#88): the Meals and Recipes screens and cook
 * mode, as the server answers them with Mealie connected (backend api/mealie.py,
 * api/mealplan.py, api/cook.py). The demo house has no Mealie, so the capture's answers
 * said "Mealie is not configured"; these are made up here instead, in US measures, and
 * kept in memory for the tab (a meal planned or a step ticked lasts until it closes).
 * Every recipe's picture is painted (pictures.js `dishArt`), never a photo.
 */

const RECIPES = [
  {
    slug: 'sheet-pan-lemon-chicken', name: 'Sheet-pan lemon chicken', description: 'Chicken thighs, potatoes and green beans on one pan.',
    time: '45 min', servings: '4', prep: '10 min', cook: '35 min',
    ingredients: ['6 bone-in chicken thighs', '1 1/2 lb small potatoes, halved', '8 oz green beans', '2 lemons', '3 tbsp olive oil', '4 cloves garlic', '1 tsp dried oregano', 'Salt and pepper'],
    steps: ['Heat the oven to 425 °F.', 'Toss the potatoes with half the oil, salt and pepper; roast 15 minutes.', 'Rub the chicken with the rest of the oil, the garlic, oregano and the zest of one lemon.', 'Add the chicken and beans to the pan with lemon slices; roast 25 minutes until golden.', 'Squeeze the second lemon over everything and serve.'],
  },
  {
    slug: 'weeknight-veggie-tacos', name: 'Weeknight veggie tacos', description: 'Black beans, roasted sweet potato and a quick slaw.',
    time: '30 min', servings: '4', prep: '10 min', cook: '20 min',
    ingredients: ['2 sweet potatoes, diced', '1 can (15 oz) black beans', '8 corn tortillas', '2 cups shredded cabbage', '1 lime', '1/2 cup sour cream', '1 tsp chili powder', 'Cilantro'],
    steps: ['Heat the oven to 400 °F and roast the sweet potato with the chili powder for 20 minutes.', 'Warm the beans with a pinch of salt.', 'Toss the cabbage with lime juice.', 'Warm the tortillas and fill them; top with sour cream and cilantro.'],
  },
  {
    slug: 'tomato-basil-pasta', name: 'Tomato basil pasta', description: 'A ten-minute sauce while the pasta cooks.',
    time: '20 min', servings: '4', prep: '5 min', cook: '15 min',
    ingredients: ['1 lb spaghetti', '1 pint cherry tomatoes', '3 cloves garlic', '1/4 cup olive oil', '1 cup fresh basil', '1/2 cup grated parmesan'],
    steps: ['Cook the pasta in well-salted water.', 'Sizzle the garlic in the oil, add the tomatoes and cook until they burst.', 'Toss with the pasta, a splash of its water, the basil and the parmesan.'],
  },
  {
    slug: 'salmon-rice-bowls', name: 'Salmon rice bowls', description: 'Glazed salmon, rice, cucumber and avocado.',
    time: '30 min', servings: '4', prep: '15 min', cook: '15 min',
    ingredients: ['4 salmon fillets', '2 cups rice', '1 cucumber', '2 avocados', '3 tbsp soy sauce', '1 tbsp honey', '1 tsp sesame seeds'],
    steps: ['Cook the rice.', 'Stir the soy sauce and honey together and brush it over the salmon.', 'Bake at 400 °F for 12 to 15 minutes.', 'Fill bowls with rice, salmon, sliced cucumber and avocado; finish with sesame seeds.'],
  },
  {
    slug: 'chicken-noodle-soup', name: 'Chicken noodle soup', description: 'The one for a cold evening.',
    time: '50 min', servings: '6', prep: '15 min', cook: '35 min',
    ingredients: ['1 lb chicken breast', '8 cups chicken broth', '3 carrots', '3 celery stalks', '1 onion', '2 cups egg noodles', '2 sprigs thyme'],
    steps: ['Soften the onion, carrots and celery in a little oil.', 'Add the broth, thyme and chicken; simmer 20 minutes.', 'Lift out the chicken and shred it.', 'Cook the noodles in the soup, return the chicken and season.'],
  },
  {
    slug: 'buttermilk-pancakes', name: 'Buttermilk pancakes', description: 'Saturday breakfast.',
    time: '25 min', servings: '4', prep: '10 min', cook: '15 min',
    ingredients: ['2 cups flour', '2 tbsp sugar', '2 tsp baking powder', '1/2 tsp baking soda', '2 cups buttermilk', '2 eggs', '3 tbsp melted butter'],
    steps: ['Whisk the dry ingredients.', 'Whisk the buttermilk, eggs and butter, and fold them in; a few lumps are fine.', 'Cook 1/4 cup at a time on a hot griddle until bubbles form, then flip.'],
  },
  {
    slug: 'turkey-chili', name: 'Turkey chili', description: 'Makes enough for lunch tomorrow.',
    time: '1 hr', servings: '6', prep: '15 min', cook: '45 min',
    ingredients: ['1 lb ground turkey', '1 onion', '1 bell pepper', '2 cans (15 oz) kidney beans', '1 can (28 oz) crushed tomatoes', '2 tbsp chili powder', '1 tsp cumin'],
    steps: ['Brown the turkey with the onion and pepper.', 'Stir in the spices for a minute.', 'Add the tomatoes and beans; simmer 40 minutes.'],
  },
  {
    slug: 'apple-crisp', name: 'Apple crisp', description: 'Oats, cinnamon and whatever apples are around.',
    time: '55 min', servings: '8', prep: '15 min', cook: '40 min',
    ingredients: ['6 apples, sliced', '1 cup rolled oats', '3/4 cup flour', '3/4 cup brown sugar', '1/2 cup butter', '1 tsp cinnamon'],
    steps: ['Heat the oven to 350 °F.', 'Spread the apples in a baking dish.', 'Rub the oats, flour, sugar, butter and cinnamon together and scatter over.', 'Bake 40 minutes until bubbling.'],
  },
];

/** What each day of the week has, from today: [slot, slug or a plain title]. */
const PLAN = [
  [['dinner', 'sheet-pan-lemon-chicken']],
  [['dinner', 'weeknight-veggie-tacos']],
  [['dinner', 'tomato-basil-pasta'], ['dessert', 'apple-crisp']],
  [],
  [['dinner', 'salmon-rice-bowls']],
  [['breakfast', 'buttermilk-pancakes'], ['dinner', 'turkey-chili']],
  [['dinner', 'Leftovers night']],
];

const SLOTS = ['breakfast', 'lunch', 'dinner', 'side', 'snack', 'dessert', 'drink'];
const PLANNED_SLOTS = SLOTS.slice(0, 4);

/** A recipe's row (backend mealie/client.py `normalise_summary`). */
function summary(r) {
  return { id: r.slug, slug: r.slug, name: r.name, description: r.description, image: `/api/mealie/image/${r.slug}`, time: r.time, servings: r.servings };
}

/** A whole recipe (`normalise_recipe`). */
function full(r) {
  return { ...summary(r), ingredients: [...r.ingredients], steps: r.steps.map((text) => ({ title: '', text })), prep: r.prep, cook: r.cook, total: r.time };
}

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const dayOf = (text, now) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text ?? '');
  return m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : new Date(now.getFullYear(), now.getMonth(), now.getDate());
};

/**
 * The house's recipes, meal plan and cook mode.
 * @param {{ clock: () => Date, push: (message: object) => void, addToList: (items: string[]) => string[] }} opts
 *   `push` reaches every open screen (the server's `cook` push); `addToList` puts lines on the
 *   house's shopping list and answers those it added.
 */
/* Meals to groceries, as the demo shows it: the real server reads amounts and
 * adds them up (backend groceries/parse.py); here the same thing from two
 * recipes is one line by name, and the aisles come from this short table of
 * what the made-up recipes use. */
export const DEMO_AISLES = ['produce', 'bakery', 'meat_fish', 'dairy', 'pantry', 'frozen', 'drinks', 'household', 'other'];
const AISLE_WORDS = {
  produce: ['potato', 'green bean', 'lemon', 'garlic', 'cabbage', 'lime', 'cilantro', 'tomato', 'basil', 'cucumber', 'avocado', 'carrot', 'celery', 'onion', 'thyme', 'bell pepper', 'apple', 'banana'],
  bakery: ['tortilla'],
  meat_fish: ['chicken thigh', 'chicken breast', 'salmon', 'turkey'],
  dairy: ['sour cream', 'parmesan', 'buttermilk', 'egg', 'butter', 'milk'],
  pantry: ['oil', 'oregano', 'salt', 'bean', 'chili powder', 'spaghetti', 'rice', 'soy sauce', 'honey', 'sesame', 'broth', 'noodle', 'flour', 'sugar', 'baking', 'cumin', 'oat', 'cinnamon', 'coffee'],
  household: ['candle'],
};
const STAPLES = ['salt', 'pepper', 'salt and pepper', 'water', 'oil', 'olive oil'];
const MEASURE = /^(cups?|tbsp|tsp|oz|lbs?|cans?|cloves?|pints?|sprigs?|small|large)$/;

/** "1 1/2 lb small potatoes, halved" -> "potatoes": the thing a demo line is about. */
export function demoThing(line) {
  let words = String(line).replace(/\([^)]*\)/g, ' ').split(',')[0].trim().split(/\s+/);
  while (words.length > 1 && (/^[\d/.]+$/.test(words[0]) || MEASURE.test(words[0].toLowerCase()))) words = words.slice(1);
  return words.join(' ');
}

/** The aisle of a demo item, by the table above. */
export function demoAisle(text) {
  const thing = ` ${demoThing(text).toLowerCase()}`;
  let best = ['other', ''];
  for (const [aisle, words] of Object.entries(AISLE_WORDS)) {
    for (const word of words) if (thing.includes(word) && word.length > best[1].length) best = [aisle, word];
  }
  return best[0];
}

export function createMeals({ clock, push = () => {}, addToList = () => [], listItems = () => [] }) {
  const today = clock();
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  let next = 1;
  // Meals to groceries: whether the list has had ingredients, and items moved to another aisle.
  let fed = false;
  const moved = new Map();
  /** The planned meals: {id, date, slot, title, note, slug}. */
  let entries = PLAN.flatMap((meals, offset) => meals.map(([slot, what]) => {
    const d = new Date(start);
    d.setDate(d.getDate() + offset);
    const recipe = RECIPES.find((r) => r.slug === what);
    return { id: `demo-${next++}`, date: iso(d), slot, title: recipe ? '' : what, note: '', slug: recipe?.slug ?? null };
  }));

  const entry = (e) => {
    const recipe = RECIPES.find((r) => r.slug === e.slug);
    return { id: e.id, date: e.date, slot: e.slot, title: e.title || recipe?.name || '', note: e.note, recipe: recipe ? summary(recipe) : null };
  };
  const rank = (slot) => (SLOTS.includes(slot) ? SLOTS.indexOf(slot) : SLOTS.length);

  function week(startText, days) {
    const first = dayOf(startText, clock());
    const out = [];
    for (let i = 0; i < days; i += 1) {
      const d = new Date(first);
      d.setDate(d.getDate() + i);
      const meals = entries.filter((e) => e.date === iso(d)).map(entry)
        .sort((a, b) => rank(a.slot) - rank(b.slot) || a.title.localeCompare(b.title));
      out.push({ date: iso(d), meals });
    }
    const end = new Date(first);
    end.setDate(end.getDate() + days - 1);
    return { available: true, slots: PLANNED_SLOTS, start: iso(first), end: iso(end), days: out };
  }

  function search(q, limit) {
    const words = String(q ?? '').toLowerCase().trim();
    return RECIPES.filter((r) => !words || `${r.name} ${r.description}`.toLowerCase().includes(words)).slice(0, limit).map(summary);
  }

  /* --- cook mode (backend cook/service.py, in memory) --- */
  const progress = {};
  let timers = [];
  const now = () => clock().getTime() / 1000;
  function cookState() {
    const t = now();
    for (const timer of timers) {
      if (timer.state === 'running' && timer.ends_at <= t) Object.assign(timer, { state: 'done', ended_at: timer.ends_at, ends_at: null });
    }
    timers = timers.filter((timer) => !(timer.state === 'done' && t - timer.ended_at > 600));
    return {
      progress: Object.fromEntries(Object.entries(progress).map(([slug, p]) => [slug, { done: [...p.done].sort((a, b) => a - b), touched: p.touched }])),
      timers: timers.map((timer) => ({
        ...timer,
        remaining: timer.state === 'running' ? Math.max(0, timer.ends_at - t) : timer.remaining,
      })),
      now: t,
      stale_hours: 12,
    };
  }
  const changed = () => {
    const body = cookState();
    push({ type: 'cook', ...body });
    return body;
  };

  const json = (body, status = 200) => ({ status, body });

  /** [method, pattern, handler(url, body, match)], as server.js `ROUTES`. */
  const routes = [
    ['GET', /^\/api\/mealie\/status$/, () => json({ available: true, version: 'demo' })],
    ['GET', /^\/api\/mealie\/config$/, () => json({ configured: true, base_url: 'http://mealie.demo.invalid', has_token: true })],
    ['GET', /^\/api\/mealie\/recipes$/, (u) => json({ items: search(u.searchParams.get('q'), Number(u.searchParams.get('limit') ?? 20)) })],
    ['GET', /^\/api\/mealie\/recipes\/([^/]+)$/, (u, b, m) => {
      const recipe = RECIPES.find((r) => r.slug === decodeURIComponent(m[1]));
      return recipe ? json(full(recipe)) : json({ detail: 'Mealie does not have that' }, 404);
    }],
    ['GET', /^\/api\/mealie\/mealplan$/, (u) => json(week(u.searchParams.get('start'), Math.min(31, Number(u.searchParams.get('days') ?? 7) || 7)))],
    ['GET', /^\/api\/mealie\/tonight$/, (u) => {
      const day = iso(dayOf(u.searchParams.get('date'), clock()));
      const dinner = entries.find((e) => e.date === day && e.slot === 'dinner');
      return json({ available: true, dinner: dinner ? entry(dinner) : null });
    }],
    ['GET', /^\/api\/mealie\/suggest$/, (u) => {
      const skip = new Set((u.searchParams.get('exclude') ?? '').split(',').filter(Boolean));
      const pool = RECIPES.filter((r) => !skip.has(r.slug));
      const list = pool.length ? pool : RECIPES;
      return json({ recipe: summary(list[Math.floor(Math.random() * list.length)]) });
    }],
    ['POST', /^\/api\/mealie\/mealplan$/, (u, b) => {
      const recipe = RECIPES.find((r) => r.slug === b.recipe_id || r.slug === b.slug);
      if (b.replace) entries = entries.filter((e) => !(e.date === b.date && e.slot === b.slot));
      const made = { id: `demo-${next++}`, date: b.date, slot: b.slot ?? 'dinner', title: recipe ? '' : String(b.title ?? ''), note: '', slug: recipe?.slug ?? null };
      entries.push(made);
      return json({ ok: true, id: made.id });
    }],
    ['POST', /^\/api\/mealie\/mealplan\/clear$/, (u, b) => {
      entries = entries.filter((e) => e.id !== b.id);
      return json({ ok: true });
    }],
    ['POST', /^\/api\/mealie\/mealplan\/shopping$/, (u, b) => {
      const plan = week(b.start, Number(b.days ?? 7) || 7);
      const slugs = [...new Set(plan.days.flatMap((d) => d.meals).map((m) => m.recipe?.slug).filter(Boolean))];
      const wanted = slugs.flatMap((slug) => RECIPES.find((r) => r.slug === slug)?.ingredients ?? []);
      const added = addToList(wanted);
      return json({ target: 'home_assistant', list: 'todo.shopping_list', recipes: slugs.length, added,
        already: wanted.filter((w) => !added.includes(w)) });
    }],
    ['POST', /^\/api\/groceries\/review$/, (u, b) => {
      const plan = b.recipe ? null : week(b.start, Number(b.days ?? 7) || 7);
      const slugs = b.recipe ? [b.recipe] : [...new Set(plan.days.flatMap((d) => d.meals).map((m) => m.recipe?.slug).filter(Boolean))];
      const lines = slugs.flatMap((slug) => RECIPES.find((r) => r.slug === slug)?.ingredients ?? []);
      const have = new Set(listItems().map((text) => demoThing(text).toLowerCase()));
      const things = new Map();
      for (const line of lines) {
        const key = demoThing(line).toLowerCase();
        things.set(key, [...(things.get(key) ?? []), line]);
      }
      const items = [...things].map(([key, from]) => {
        const name = key[0].toUpperCase() + key.slice(1);
        const staple = STAPLES.includes(key);
        const already = have.has(key);
        return { key, name, text: from.length === 1 ? from[0] : name, amount: '', aisle: demoAisle(key), staple, already, checked: !staple && !already };
      }).sort((a, b2) => DEMO_AISLES.indexOf(a.aisle) - DEMO_AISLES.indexOf(b2.aisle));
      return json({ available: true, target: 'home_assistant', lists: [{ id: 'todo.shopping_list', name: 'Shopping list' }],
        list: 'todo.shopping_list', recipes: slugs.length, aisles: DEMO_AISLES, items });
    }],
    ['POST', /^\/api\/groceries\/add$/, (u, b) => {
      const items = [...(b.items ?? [])].sort((a, b2) => DEMO_AISLES.indexOf(a.aisle) - DEMO_AISLES.indexOf(b2.aisle));
      for (const item of items) moved.set(demoThing(item.text).toLowerCase(), item.aisle);
      fed = true;
      const added = addToList(items.map((item) => item.text));
      return json({ target: 'home_assistant', list: 'todo.shopping_list', added, failed: 0 });
    }],
    ['POST', /^\/api\/groceries\/aisle$/, (u, b) => {
      moved.set(demoThing(b.item).toLowerCase(), b.aisle);
      return json({ ok: true });
    }],
    ['GET', /^\/api\/cook$/, () => json(cookState())],
    ['POST', /^\/api\/cook\/progress\/([^/]+)\/step$/, (u, b, m) => {
      const slug = decodeURIComponent(m[1]);
      const p = progress[slug] ?? (progress[slug] = { done: new Set(), touched: now() });
      if (b.done) p.done.add(Number(b.step));
      else p.done.delete(Number(b.step));
      p.touched = now();
      return json(changed());
    }],
    ['POST', /^\/api\/cook\/progress\/([^/]+)\/reset$/, (u, b, m) => {
      delete progress[decodeURIComponent(m[1])];
      return json(changed());
    }],
    ['POST', /^\/api\/cook\/timers$/, (u, b) => {
      const seconds = Math.max(1, Math.min(86_400, Number(b.seconds) || 60));
      timers.push({ id: `t${next++}`, slug: b.slug, recipe: b.recipe ?? '', step: Number(b.step ?? 0), key: b.key ?? '', label: b.label ?? '',
        seconds, state: 'running', ends_at: now() + seconds, ended_at: null, remaining: null });
      return json(changed());
    }],
    ['POST', /^\/api\/cook\/timers\/([^/]+)\/(pause|resume|cancel)$/, (u, b, m) => {
      const timer = timers.find((x) => x.id === decodeURIComponent(m[1]));
      if (!timer) return json({ detail: 'No such timer' }, 404);
      const t = now();
      if (m[2] === 'pause' && timer.state === 'running') Object.assign(timer, { state: 'paused', remaining: Math.max(0, timer.ends_at - t), ends_at: null });
      if (m[2] === 'resume' && timer.state === 'paused') Object.assign(timer, { state: 'running', ends_at: t + (timer.remaining ?? 0), remaining: null });
      if (m[2] === 'cancel') timers = timers.filter((x) => x !== timer);
      return json(changed());
    }],
  ];

  /** The shopping list as the screens read it: with aisles once the demo's
   *  visitor has sent a meal's ingredients to it, plain until then. */
  const listed = (items) => (fed
    ? { items: items.map((item) => ({ ...item, aisle: moved.get(demoThing(item.summary).toLowerCase()) ?? demoAisle(item.summary) })), aisles: DEMO_AISLES }
    : { items });

  return { routes, recipes: RECIPES, listed };
}
