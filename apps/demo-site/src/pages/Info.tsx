import type { CSSProperties } from "react";
import { BUSINESS } from "../data/business";
import { CateringSection } from "../sections/Catering";
import { ContactSection } from "../sections/Contact";
import { DeliverySection } from "../sections/Delivery";
import { FaqSection } from "../sections/Faq";
import { HoursSection } from "../sections/Hours";
import { money } from "../store/rules";

const SECTIONS: [string, string][] = [
  ["hours", "Hours & location"],
  ["delivery", "Pickup & delivery"],
  ["catering", "Events & catering"],
  ["faq", "FAQ"],
  ["contact", "Contact"],
];

/** Visit & info: everything that used to be six pages, one section each, so old links land on
 * their section (see REDIRECTS in routes.ts). The sections keep the full text the chatbot reads. */
export function InfoPage() {
  const d = BUSINESS.delivery;
  return (
    <>
      <div className="page-head">
        <h1>Visit &amp; info</h1>
        <p className="lead">
          Hours, address, pickup and delivery, events and catering, and answers to common questions, all on one page.
        </p>
      </div>
      <div className="grid" style={{ "--min": "190px" } as CSSProperties}>
        <div className="card">
          <p className="stat">{money(d.fee)}</p>
          <p className="muted">Delivery, free from {money(d.freeFrom)}</p>
        </div>
        <div className="card">
          <p className="stat">{money(d.minimum)}</p>
          <p className="muted">Delivery minimum; pickup has none</p>
        </div>
        <div className="card">
          <p className="stat">15–20 min</p>
          <p className="muted">Pickup, ready at the counter</p>
        </div>
        <div className="card">
          <p className="stat">35–50 min</p>
          <p className="muted">Delivery in Saint-Roch and nearby</p>
        </div>
      </div>
      <div className="with-aside block">
        <nav className="side-nav sticky" aria-label="On this page">
          {SECTIONS.map(([id, label]) => (
            <a key={id} href={`#${id}`}>
              {label}
            </a>
          ))}
        </nav>
        <div className="content">
          <section id="hours" className="info-section">
            <HoursSection />
          </section>
          <section id="delivery" className="info-section">
            <DeliverySection />
          </section>
          <section id="catering" className="info-section">
            <CateringSection />
          </section>
          <section id="faq" className="info-section">
            <FaqSection />
          </section>
          <section id="contact" className="info-section card">
            <ContactSection />
          </section>
        </div>
      </div>
    </>
  );
}
