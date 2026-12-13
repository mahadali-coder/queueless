"use client";

import styles from "../../../../components/queues/account.module.css";
import { Shell, useQueues } from "../../../../components/queues/Shell";

const LINKS = [
  ["footerUniversity", "https://www.ozyegin.edu.tr"],
  ["footerLibrary", "https://library.ozyegin.edu.tr/en/opening-hours"],
  ["footerShuttle", "https://shuttle.ozyegin.edu.tr/?lang=en"],
] as const;

function About() {
  const { t } = useQueues();
  return (
    <article className={styles.about}>
      <h1>{t.about.title}</h1>
      <p>{t.about.intro}</p>
      {t.about.sections.map((section) => (
        <section key={section.heading}>
          <h2>{section.heading}</h2>
          <ul>
            {section.items.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </section>
      ))}
      <ul className={styles.aboutLinks}>
        {LINKS.map(([label, href]) => (
          <li key={href}>
            <a href={href} target="_blank" rel="noopener noreferrer">
              {t[label]}
            </a>
          </li>
        ))}
      </ul>
    </article>
  );
}

export default function AboutPage() {
  return (
    <Shell active="about">
      <About />
    </Shell>
  );
}
