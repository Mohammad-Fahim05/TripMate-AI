import type { DietaryTag } from "../types/trip";

export const DIETARY_OPTIONS: { tag: DietaryTag; label: string }[] = [
  { tag: "vegetarian", label: "Vegetarian" },
  { tag: "vegan", label: "Vegan" },
  { tag: "halal", label: "Halal" },
  { tag: "kosher", label: "Kosher" },
  { tag: "gluten_free", label: "Gluten-free" },
];

export const DIETARY_LABEL: Record<DietaryTag, string> = Object.fromEntries(
  DIETARY_OPTIONS.map((o) => [o.tag, o.label]),
) as Record<DietaryTag, string>;
