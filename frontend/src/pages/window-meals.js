/**
 * Tonight's dinner on the window's glance (pages/window.js): "Tonight: Chili"
 * in the morning brief and "Dinner: Chili" through the afternoon and evening,
 * from the week's meal plan (pages/meals.js). A house with no Mealie, or no
 * dinner planned, gets no line at all.
 *
 * `w.dinner` is the data hook: tonight's planned dinner as the server shapes
 * it (`{ title, recipe: { slug, name, image } }`), or null — for anything else
 * on the face that wants it, the morning brief included.
 *
 * Config: `meals: false` turns it off; `meals: { from: "14:00", until: "21:00" }`
 * moves the hours the evening line shows.
 */

import { dinnerLine, isoDay } from './meals-day.js';

export function installMeals(w) {
  w.dinner = null;
  const options = () => (w.config.meals && typeof w.config.meals === 'object' ? w.config.meals : {});

  async function refreshMeals() {
    if (w.config.meals === false || !w.live.api?.mealTonight) return;
    try {
      const body = await w.live.api.mealTonight(isoDay(new Date()));
      w.dinner = body?.dinner ?? null;
    } catch {
      // A glance line is additive: Mealie down is the same as nothing planned.
      w.dinner = null;
    }
    w.paintLines?.(w.live.states);
  }

  /** The glance's dinner line, or nothing. */
  const mealLines = (morning) => {
    const text = dinnerLine(w.dinner, { morning, from: options().from, until: options().until });
    return text ? [text] : [];
  };

  Object.assign(w, { refreshMeals, mealLines });
}
