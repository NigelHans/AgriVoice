/**
 * Filipino names for the crops the backend stores in English (backend/app/services/price_sync.py
 * CROP_MAPPING and backend/import_psa_prices.py CROPS). Shown next to the English name and matched by the Market search.
 * shortcut: Tagalog names only; add Cebuano/Ilocano names after a native-speaker review.
 */
export const LOCAL_CROP_NAMES: Record<string, string> = {
  "Rice": "Bigas",
  "Well-milled Rice": "Bigas (well-milled)",
  "Potato": "Patatas",
  "Mung Bean": "Munggo",
  "Peanut": "Mani",
  "Lakatan Banana": "Saging na lakatan",
  "Latundan Banana": "Saging na latundan",
  "Saba Banana": "Saging na saba",
  "Bitter Gourd": "Ampalaya",
  "Bottle Gourd": "Upo",
  "Cabbage": "Repolyo",
  "Chinese Cabbage": "Pechay Baguio",
  "Calamansi": "Kalamansi",
  "Carrot": "Karot",
  "Cucumber": "Pipino",
  "Chayote": "Sayote",
  "Coconut": "Niyog",
  "Eggplant": "Talong",
  "Garlic": "Bawang",
  "Ginger": "Luya",
  "Carabao Mango": "Manggang kalabaw",
  "Onion": "Sibuyas",
  "Squash": "Kalabasa",
  "Tomato": "Kamatis",
  "Green Bean": "Baguio beans",
  "String Bean": "Sitaw",
  // PSA OpenSTAT crops (backend/import_psa_prices.py CROPS)
  "Special Rice": "Bigas (special)",
  "Sweet Corn": "Mais (sweet corn)",
  "White Corn": "Puting mais",
  "Yellow Corn": "Dilaw na mais",
  "Cassava": "Kamoteng kahoy",
  "Taro": "Gabi",
  "Sweet Potato": "Kamote",
  "Radish": "Labanos",
  "Purple Yam": "Ube",
  "Native Onion": "Sibuyas Tagalog",
  "White Onion": "Puting sibuyas",
  "Sponge Gourd": "Patola",
  "Pechay": "Pechay Tagalog",
  "Spring Onion": "Dahon ng sibuyas",
  "Water Spinach": "Kangkong",
  "Sweet Potato Tops": "Talbos ng kamote",
  "Malabar Spinach": "Alugbati",
  "Cauliflower": "Koliplor",
  "Avocado": "Abukado",
  "Watermelon": "Pakwan",
  "Pineapple": "Pinya",
  "Guava": "Bayabas",
  "Lanzones": "Lansones",
  "Mandarin": "Dalanghita",
  "Indian Mango": "Manggang Indian",
};

/** "Talong (Eggplant)" in Filipino-family languages, "Eggplant" in English or when no local name is known. */
export function cropLabel(crop: string, language: string): string {
  const local = LOCAL_CROP_NAMES[crop];
  return local && language !== "en" ? `${local} (${crop})` : crop;
}

/** Search text for a crop: its English and Filipino names. */
export function cropSearchText(crop: string): string {
  return `${crop} ${LOCAL_CROP_NAMES[crop] ?? ""}`.toLowerCase();
}

export type CropCategory = "vegetables" | "fruits" | "roots" | "grains";

// Everything not listed here is a vegetable (leafy and fruit vegetables, onions, garlic, ginger)
const CROP_CATEGORIES: Record<string, CropCategory> = {
  "Rice": "grains", "Well-milled Rice": "grains", "Special Rice": "grains",
  "Sweet Corn": "grains", "White Corn": "grains", "Yellow Corn": "grains",
  "Mung Bean": "grains", "Peanut": "grains",
  "Potato": "roots", "Sweet Potato": "roots", "Cassava": "roots", "Taro": "roots",
  "Purple Yam": "roots", "Radish": "roots", "Carrot": "roots",
  "Lakatan Banana": "fruits", "Latundan Banana": "fruits", "Saba Banana": "fruits",
  "Calamansi": "fruits", "Coconut": "fruits", "Carabao Mango": "fruits", "Indian Mango": "fruits",
  "Avocado": "fruits", "Watermelon": "fruits", "Pineapple": "fruits", "Papaya": "fruits",
  "Guava": "fruits", "Lanzones": "fruits", "Mandarin": "fruits", "Dalandan": "fruits",
};

export function cropCategory(crop: string): CropCategory {
  return CROP_CATEGORIES[crop] ?? "vegetables";
}

