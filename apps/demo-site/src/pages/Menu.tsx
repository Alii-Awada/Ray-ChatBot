import { useState } from "react";
import { MenuSummary } from "../components/OrderSummary";
import { MENU, TAG_INFO, type Product, type Tag } from "../data/menu";
import { AllergensSection } from "../sections/Allergens";
import { money } from "../store/rules";
import { useDispatch } from "../store/useOrderStore";

/** One menu item. Keep this markup: the chatbot's crawler reads the product from the button's
 * data-id/data-name/data-price, and the <article> + <h3> gives each item its own search section. */
function MenuItem({ item, hidden }: { item: Product; hidden: boolean }) {
  const dispatch = useDispatch();
  const words = item.tags.map((t) => TAG_INFO[t].word).join(", ");
  return (
    <article className="item" hidden={hidden}>
      <div className="item-head">
        <h3 className="item-name">{item.name}</h3>
        <p className="item-price">{money(item.price)}</p>
      </div>
      <p className="item-desc">
        {item.desc}
        {words && ` (${words})`}
      </p>
      <div className="item-foot">
        <span className="tags">
          {item.tags.map((t) => (
            <span key={t} className={TAG_INFO[t].className} title={TAG_INFO[t].title}>
              {t}
            </span>
          ))}
        </span>
        <button
          className="btn sm"
          type="button"
          data-add=""
          data-id={item.id}
          data-name={item.name}
          data-price={item.price.toFixed(2)}
          onClick={() =>
            dispatch({ type: "cart/add", line: { id: item.id, name: item.name, price: item.price } })
          }
        >
          Add to order
        </button>
      </div>
    </article>
  );
}

const FILTERS: Tag[] = ["V", "VG", "GF", "S"];

export function MenuPage() {
  // Filters only hide items in the browser; the prerendered page (what the chatbot reads) has all.
  const [only, setOnly] = useState<Tag[]>([]);
  const shown = (item: Product) => only.every((t) => item.tags.includes(t));
  const toggle = (t: Tag) => setOnly(only.includes(t) ? only.filter((x) => x !== t) : [...only, t]);

  return (
    <>
      <div className="page-head">
        <h1>Menu</h1>
        <p className="lead">
          Wood-fired pizza, small plates and desserts. Prices in Canadian dollars, before taxes (GST 5% and QST
          9.975%). Order for pickup or delivery with the <strong>Add to order</strong> buttons, or come in and sit down.
        </p>
        <p className="muted">
          Legend: <span className="tag">V</span> vegetarian · <span className="tag">VG</span> vegan ·{" "}
          <span className="tag gf">GF</span> gluten-free · <span className="tag hot">S</span> spicy. Every pizza is 12
          inches (about 30 cm), 8 slices. Gluten-free crust on any pizza: +$4.00. Ask about allergens before you order:
          see <a href="#allergens">Allergens &amp; dietary needs</a>.
        </p>
      </div>
      <div className="menu-bar">
        <ul className="menu-nav" aria-label="Menu sections">
          {MENU.map((s) => (
            <li key={s.anchor}>
              <a href={`#${s.anchor}`}>{s.short}</a>
            </li>
          ))}
          <li>
            <a href="#allergens">Allergens</a>
          </li>
        </ul>
        <div className="filters" role="group" aria-label="Show only">
          <span>Show only:</span>
          {FILTERS.map((t) => (
            <button key={t} className="chip" type="button" aria-pressed={only.includes(t)} onClick={() => toggle(t)}>
              {TAG_INFO[t].title}
            </button>
          ))}
        </div>
      </div>
      <div className="with-aside">
        <div className="content">
          {MENU.map((s) => {
            const visible = s.items.filter(shown).length;
            return (
              <section key={s.anchor} id={s.anchor} className="menu-section" aria-labelledby={`${s.anchor}-title`}>
                <h2 id={`${s.anchor}-title`}>{s.title}</h2>
                {s.intro && <p>{s.intro}</p>}
                <div className="menu-list">
                  {s.items.map((item) => (
                    <MenuItem key={item.id} item={item} hidden={!shown(item)} />
                  ))}
                </div>
                {visible === 0 && <p className="empty">Nothing in this section matches your filters.</p>}
              </section>
            );
          })}
          <section id="allergens" className="info-section card soft">
            <AllergensSection />
          </section>
        </div>
        <MenuSummary />
      </div>
    </>
  );
}
