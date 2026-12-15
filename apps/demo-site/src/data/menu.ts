/** The menu: the single list of products. The menu page renders it, the cart and the chatbot
 * bridge price from it, and the chatbot's crawler reads its markup (data-id/data-name/data-price). */

export type Tag = "V" | "VG" | "GF" | "S";

export interface Product {
  id: string;
  name: string;
  price: number;
  desc: string;
  tags: Tag[];
}

export interface MenuSection {
  anchor: string;
  title: string;
  short: string;
  intro?: string;
  items: Product[];
}

export const TAG_INFO: Record<Tag, { title: string; word: string; className: string }> = {
  V: { title: "Vegetarian", word: "vegetarian", className: "tag" },
  VG: { title: "Vegan", word: "vegan", className: "tag" },
  GF: { title: "Gluten-free", word: "gluten-free", className: "tag gf" },
  S: { title: "Spicy", word: "spicy", className: "tag hot" },
};

function p(id: string, name: string, price: number, desc: string, ...tags: Tag[]): Product {
  return { id, name, price, desc, tags };
}

export const MENU: MenuSection[] = [
  {
    anchor: "rosse",
    title: "Red pizzas (tomato base)",
    short: "Red pizzas",
    intro:
      "Our dough rests 48 hours and bakes in 90 seconds in a 450 °C wood-fired oven. San Marzano tomato sauce.",
    items: [
      p("margherita", "Margherita", 17, "Tomato, fior di latte mozzarella, fresh basil and olive oil.", "V"),
      p("marinara", "Marinara", 14, "Tomato, garlic, oregano and olive oil. No cheese.", "VG"),
      p("diavola", "Diavola", 21, "Tomato, mozzarella, spicy soppressata salami and chili honey.", "S"),
      p("funghi-salsiccia", "Funghi e Salsiccia", 22.5, "Tomato, mozzarella, fennel pork sausage and roasted cremini mushrooms."),
      p("capricciosa", "Capricciosa", 22, "Tomato, mozzarella, ham, artichokes, mushrooms and black olives."),
    ],
  },
  {
    anchor: "bianche",
    title: "White pizzas (no tomato)",
    short: "White pizzas",
    items: [
      p("quattro-formaggi", "Quattro Formaggi", 21.5, "Mozzarella, gorgonzola, fontina and parmigiano, with honey on the side.", "V"),
      p("patate-rosmarino", "Patate e Rosmarino", 19, "Thin-sliced potato, rosemary, smoked mozzarella and sea salt.", "V"),
      p("fig-prosciutto", "Fig & Prosciutto", 24, "Fig jam, goat cheese, prosciutto di Parma and arugula, added after baking."),
      p("green-garden", "Green Garden", 20, "Cashew mozzarella, zucchini, roasted peppers, red onion and basil pesto without cheese. Contains cashews and pine nuts.", "VG"),
    ],
  },
  {
    anchor: "plates",
    title: "Small plates & salads",
    short: "Small plates & salads",
    items: [
      p("garlic-knots", "Garlic Knots (6)", 8, "Pizza dough knots with garlic butter, parsley and parmigiano.", "V"),
      p("arancini", "Arancini (3)", 11.5, "Fried risotto balls filled with mozzarella, with tomato sauce for dipping.", "V"),
      p("burrata", "Burrata", 16, "Creamy burrata, heirloom tomatoes, basil oil and flaky salt. Served without bread.", "V", "GF"),
      p("caesar-salad", "Caesar Salad", 13, "Romaine, parmigiano, sourdough croutons and anchovy dressing."),
      p("arugula-pear-salad", "Arugula & Pear Salad", 12.5, "Arugula, pear, candied walnuts and shaved pecorino with lemon vinaigrette. Contains walnuts.", "V", "GF"),
    ],
  },
  {
    anchor: "kids",
    title: "Kids (12 and under)",
    short: "Kids (12 and under)",
    intro: "Served with a small lemonade or milk.",
    items: [p("kids-pizza", "Kids' Cheese Pizza", 10, "An 8-inch pizza with tomato and mozzarella.", "V")],
  },
  {
    anchor: "desserts",
    title: "Desserts",
    short: "Desserts",
    items: [
      p("tiramisu", "Tiramisù", 9.5, "Mascarpone, espresso-soaked ladyfingers and cocoa. Contains egg.", "V"),
      p("nutella-calzone", "Nutella Calzone", 12, "Wood-fired dough folded over Nutella, with powdered sugar. Contains hazelnuts. Serves two.", "V"),
      p("affogato", "Affogato", 7.5, "Vanilla gelato drowned in a shot of espresso.", "V", "GF"),
      p("lemon-sorbet", "Lemon Sorbet", 6.5, "Two scoops of Sicilian lemon sorbet.", "VG", "GF"),
    ],
  },
  {
    anchor: "drinks",
    title: "Drinks",
    short: "Drinks",
    intro: "Wine and beer are served in the dining room only; they cannot be ordered for pickup or delivery.",
    items: [
      p("lemonade", "House Lemonade", 5, "Fresh lemon and a little cane sugar, 16 oz. Basil lemonade on request.", "VG", "GF"),
      p("sparkling-water", "San Pellegrino (500 ml)", 4, "Sparkling mineral water.", "VG", "GF"),
      p("chinotto", "Chinotto", 4.5, "Bitter-orange Italian soda, 355 ml can.", "VG", "GF"),
      p("espresso", "Espresso", 3.5, "Double shot. Oat milk for a macchiato: +$0.75.", "VG", "GF"),
    ],
  },
];

const BY_ID = new Map(MENU.flatMap((s) => s.items).map((item) => [item.id, item]));

export function findProduct(id: string): Product | undefined {
  return BY_ID.get(id);
}

export function allProducts(): Product[] {
  return [...BY_ID.values()];
}
