import "./practice.css";

// This is a regular JavaScript object.
// Later we will learn how to describe its shape with a TypeScript type.
const demoMetrics = [
  { label: "Доступный баланс", value: "24 850 BYN", note: "Демонстрационные данные" },
  { label: "Поступления", value: "+8 420 BYN", note: "За текущий период" },
];

export function PracticeCard() {
  return (
    <section className="practice-card">
      <p className="practice-eyebrow">VADAROD · ПЕСОЧНИЦА</p>

      <h2>Рабочая панель</h2>
      <p className="practice-description">
        Это отдельный учебный компонент. Изменяй его и наблюдай за результатом.
      </p>

      <div className="practice-metrics">
        {demoMetrics.map((metric) => (
          <article className="practice-metric" key={metric.label}>
            <span>{metric.label}</span>
            <strong>{metric.value}</strong>
            <small>{metric.note}</small>
          </article>
        ))}
      </div>
    </section>
  );
}
