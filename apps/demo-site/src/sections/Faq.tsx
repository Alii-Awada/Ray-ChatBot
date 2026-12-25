import type { ReactNode } from "react";

const FAQ: [string, ReactNode][] = [
  [
    "What style of pizza do you make?",
    <>
      Neapolitan-style: a thin centre and a puffy, charred crust, baked for about 90 seconds at 450 °C. The centre is
      soft by design. Ask for it "well done" if you like it crisper.
    </>,
  ],
  ["Can I get half-and-half?", "Yes, for $2.00 extra, at the price of the more expensive half."],
  [
    "Do you sell gift cards?",
    "Yes, gift cards of $25, $50 and $100 are sold at the restaurant. They can be used in the dining room and at pickup, not for delivery or online. They never expire.",
  ],
  ["Is there a loyalty program?", "Yes: ask for a stamp card. Buy 9 pizzas and the 10th is free (up to $22)."],
  [
    "Do you serve alcohol?",
    "Yes, Italian and Québec wines and local craft beer, in the dining room only. We cannot sell alcohol for pickup or delivery.",
  ],
  [
    "Are children welcome?",
    "Yes. We have a Kids' Cheese Pizza for children 12 and under, high chairs and paper to draw on. On Sundays, kids can shape their own pizza between 12:00 and 15:00.",
  ],
  ["Can I bring my own cake for a birthday?", "Yes, for a $3 per person plating fee."],
  [
    "How do I track my order?",
    <>
      Use the <a href="/order#track">order tracking</a> page with the order number you received when you ordered (it starts
      with FF-).
    </>,
  ],
  ["Do you have jobs?", "We hire pizzaiolos, servers and drivers all year. Email your CV to jobs@fernandfire.example."],
];

export function FaqSection() {
  return (
    <>
      <h2>Frequently asked questions</h2>
      {FAQ.map(([question, answer]) => (
        <details className="faq" key={question}>
          <summary>{question}</summary>
          <p>{answer}</p>
        </details>
      ))}
    </>
  );
}
