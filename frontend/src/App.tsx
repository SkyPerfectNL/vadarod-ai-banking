import { useEffect, useMemo, useRef, useState } from "react";

type View = "desk" | "activity";
type Transaction = { id: string; date: string; party: string; note: string; amount: number; status: string; ref: string };
const initialTransactions: Transaction[] = [
  { id: "01", date: "01 дек · 11:42", party: "Северный поток", note: "Поставка оборудования · счёт 184", amount: -4850, status: "Исполнено", ref: "TRX-02841" },
  { id: "02", date: "01 дек · 09:18", party: "ИП Ковалёв А. А.", note: "Оплата по договору № 19", amount: 12400, status: "Зачислено", ref: "TRX-02840" },
  { id: "03", date: "30 ноя · 16:05", party: "ТехноСнаб", note: "Комплектующие и материалы", amount: -1280.5, status: "Исполнено", ref: "TRX-02839" },
  { id: "04", date: "30 ноя · 12:31", party: "Белтелеком", note: "Услуги связи · договор 0091", amount: -96, status: "Исполнено", ref: "TRX-02838" },
  { id: "05", date: "28 ноя · 15:22", party: "ГринМаркет", note: "Возврат по договору поставки", amount: 620, status: "Зачислено", ref: "TRX-02837" },
  { id: "06", date: "28 ноя · 10:04", party: "Аренда офиса", note: "Арендная плата за декабрь", amount: -1500, status: "Исполнено", ref: "TRX-02836" },
];
const fmt = (n: number) => new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Math.abs(n));
function App() {
  const [view, setView] = useState<View>("desk");
  const [query, setQuery] = useState("");
  const [answer, setAnswer] = useState("");
  const [search, setSearch] = useState("");
  const [paymentOpen, setPaymentOpen] = useState(false);
  const [paymentState, setPaymentState] = useState<"draft" | "approved">("draft");
  const [transactions] = useState(initialTransactions);
  const filtered = useMemo(() => transactions.filter(t => [t.party,t.note,t.ref].join(" ").toLowerCase().includes(search.toLowerCase())), [search, transactions]);
  const runQuery = (text = query) => {
    const q = text.toLowerCase();
    if (!q.trim()) return;
    if (q.includes("послед") || q.includes("платёж") || q.includes("платеж") || q.includes("север")) {
      setAnswer("Нашёл последний платёж «Северному потоку»: 4 850,00 BYN от 1 декабря в 11:42. Статус: исполнено. Могу подготовить повторный платёж на те же реквизиты.");
    } else if (q.includes("остат") || q.includes("баланс") || q.includes("прогноз")) {
      setAnswer("Доступный остаток: 128 450,80 BYN. По текущим регулярным расходам прогнозируемый остаток на конец месяца составляет 104 300,00 BYN. Это демонстрационный расчёт на синтетических данных.");
    } else if (q.includes("повтор") || q.includes("подготов")) {
      setAnswer("Подготовлен черновик повторного платежа ООО «Северный поток» на 4 850,00 BYN. Перед отправкой проверьте получателя, сумму и назначение. Платёж не отправлен.");
      setPaymentOpen(true);
    } else {
      setAnswer("Я могу найти платёж, показать остаток или подготовить повторный платёж. Введите задачу одним предложением.");
    }
    setQuery(text);
  };
  return <div className="od-shell">
    <ParticleField />
    <header className="od-header">
      <a className="od-brand" href="#" onClick={e=>e.preventDefault()}><span>VADAROD</span><small>BUSINESS</small></a>
      <nav className="od-nav" aria-label="Разделы">
        <button className={view==="desk"?"active":""} onClick={()=>setView("desk")}>Рабочий стол</button>
        <button className={view==="activity"?"active":""} onClick={()=>setView("activity")}>Операции</button>
      </nav>
      <div className="od-header-right"><span className="od-environment">ТЕСТОВАЯ СРЕДА</span><span className="od-avatar">АК</span><span className="od-user">Алексей К.</span></div>
    </header>
    <main className="od-main">
      <div className="od-page-head">
        <div><div className="od-overline">NORTHSTAR STUDIO <span>/</span> БИЗНЕС-СЧЁТ</div><h1>{view==="desk"?"Рабочий стол":"Журнал операций"}</h1><p>{view==="desk"?"Платежи, остатки и задачи на сегодня.":"Движение средств по счетам компании."}</p></div>
        <div className="od-date">Понедельник, 1 декабря 2026</div>
      </div>
      {view==="desk" ? <>
        <section className="od-command">
          <div className="od-command-label"><div><strong>Банковский помощник</strong><small>Опишите задачу. Перед любым платежом потребуется ваше подтверждение.</small></div></div>
          <form onSubmit={e=>{e.preventDefault();runQuery();}} className="od-command-form"><input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Например: найди последний платёж Северному потоку"/><button type="submit">Выполнить <span>↗</span></button></form>
          <div className="od-shortcuts"><span>БЫСТРЫЕ ЗАПРОСЫ</span><button onClick={()=>runQuery("Найди последний платёж Северному потоку")}>Последний платёж поставщику</button><button onClick={()=>runQuery("Покажи остаток и прогноз")}>Прогноз остатка</button><button onClick={()=>runQuery("Подготовь повторный платёж")}>Повторить платёж</button></div>
          {answer && <div className="od-answer"><span>РЕЗУЛЬТАТ</span><p>{answer}</p></div>}
        </section>
        <div className="od-work-grid">
          <section className="od-ledger">
            <div className="od-section-head"><div><span className="od-overline">ДВИЖЕНИЕ СРЕДСТВ</span><h2>Последние операции</h2></div><button className="od-text-button" onClick={()=>setView("activity")}>Весь журнал ↗</button></div>
            <TransactionList rows={transactions.slice(0,5)} onSelect={()=>setView("activity")}/>
          </section>
          <aside className="od-rail">
            <section className="od-balance"><div className="od-overline">ДОСТУПНЫЙ ОСТАТОК</div><div className="od-balance-value">128 450<span>,80</span><small>BYN</small></div><div className="od-balance-foot"><span>Расчётный счёт ···· 4821</span><span>На 1 декабря</span></div><div className="od-balance-rule"/><div className="od-balance-pair"><span>Поступления за месяц</span><strong>+42 800,00</strong></div><div className="od-balance-pair"><span>Расходы за месяц</span><strong>−18 240,50</strong></div></section>
            <section className="od-pending"><div className="od-overline">ТРЕБУЕТ ДЕЙСТВИЯ <b>01</b></div><h3>Черновик платежа</h3><div className="od-pending-party">ООО «Северный поток»</div><div className="od-pending-amount">4 850,00 <small>BYN</small></div><p>Поставка оборудования</p><button onClick={()=>setPaymentOpen(true)}>Проверить реквизиты <span>→</span></button><small className="od-note">Не отправлен. Требуется подтверждение.</small></section>
            <div className="od-safety"><strong>Контроль платежей</strong><p>Помощник только подготавливает платёж. Отправка возможна после отдельного подтверждения пользователя.</p></div>
          </aside>
        </div>
      </> : <section className="od-ledger od-ledger-full">
        <div className="od-section-head"><div><span className="od-overline">ВСЕ СЧЕТА · BYN</span><h2>Операции компании</h2></div><label className="od-search"><span>⌕</span><input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Поиск по контрагенту или назначению"/></label></div>
        <TransactionList rows={filtered} onSelect={()=>{}}/>
        <div className="od-list-foot">Показано {filtered.length} из {transactions.length} операций <span>Демо-данные · обновление не подключено</span></div>
      </section>}
    </main>
    <footer className="od-footer"><span>VADAROD BUSINESS · ПРОТОТИП</span><span>Данные синтетические. Банковские операции не выполняются.</span></footer>
    {paymentOpen && <div className="od-modal-backdrop" role="presentation" onMouseDown={e=>{if(e.target===e.currentTarget)setPaymentOpen(false);}}><section className="od-modal" role="dialog" aria-modal="true" aria-labelledby="payment-title"><div className="od-modal-head"><span className="od-overline">ПЛАТЁЖНЫЙ ДОКУМЕНТ · ЧЕРНОВИК</span><button onClick={()=>setPaymentOpen(false)} aria-label="Закрыть">×</button></div>{paymentState==="draft"?<><h2 id="payment-title">Проверка платежа</h2><p className="od-modal-intro">Сверьте данные перед подтверждением. В этой демо-версии подтверждение меняет только статус интерфейса.</p><dl className="od-payment-details"><div><dt>Получатель</dt><dd>ООО «Северный поток»</dd></div><div><dt>Сумма</dt><dd className="od-payment-sum">4 850,00 BYN</dd></div><div><dt>Назначение</dt><dd>Оплата поставки оборудования</dd></div><div><dt>Основание</dt><dd>Повтор предыдущего платежа TRX-02841</dd></div><div><dt>Статус</dt><dd><span className="od-status">Ожидает подтверждения</span></dd></div></dl><div className="od-modal-actions"><button className="od-secondary" onClick={()=>setPaymentOpen(false)}>Вернуться</button><button className="od-primary" onClick={()=>setPaymentState("approved")}>Подтвердить в демо</button></div></>:<div className="od-confirmed"><div className="od-confirmed-mark">✓</div><h2 id="payment-title">Демо-подтверждение выполнено</h2><p>Статус изменён локально. Реальный платёж не отправлялся и банковский API не вызывался.</p><button className="od-primary" onClick={()=>{setPaymentOpen(false);setPaymentState("draft");}}>Закрыть</button></div>}</section></div>}
  </div>;
}

function ParticleField() {
  const fieldRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const field = fieldRef.current;
    if (!field) return;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const points: Array<{ element: HTMLSpanElement; x: number; y: number }> = [];
    const count = 42;

    for (let i = 0; i < count; i += 1) {
      const particle = document.createElement("span");
      particle.className = "od-particle";
      const x = ((i * 47 + 13) % 97) + 1;
      const y = ((i * 71 + 19) % 93) + 3;
      const size = i % 9 === 0 ? 4 : i % 4 === 0 ? 3 : 2;
      particle.style.left = `${x}%`;
      particle.style.top = `${y}%`;
      particle.style.width = `${size}px`;
      particle.style.height = `${size}px`;
      particle.style.animationDelay = `-${(i % 13) * 0.7}s`;
      particle.style.animationDuration = `${18 + (i % 11) * 2}s`;
      field.appendChild(particle);
      points.push({ element: particle, x: (x / 100) * window.innerWidth, y: (y / 100) * window.innerHeight });
    }

    if (!reducedMotion) {
      const handleMove = (event: PointerEvent) => {
        for (const point of points) {
          const dx = point.x - event.clientX;
          const dy = point.y - event.clientY;
          const distance = Math.hypot(dx, dy);
          const radius = 145;
          if (distance < radius && distance > 0) {
            const force = (1 - distance / radius) * 58;
            point.element.style.translate = `${(dx / distance) * force}px ${(dy / distance) * force}px`;
            point.element.style.opacity = String(0.45 + (1 - distance / radius) * 0.55);
          } else {
            point.element.style.translate = "0 0";
            point.element.style.opacity = "";
          }
        }
      };
      const reset = () => {
        for (const point of points) {
          point.element.style.translate = "0 0";
          point.element.style.opacity = "";
        }
      };
      window.addEventListener("pointermove", handleMove, { passive: true });
      window.addEventListener("blur", reset);
      return () => {
        window.removeEventListener("pointermove", handleMove);
        window.removeEventListener("blur", reset);
        field.replaceChildren();
      };
    }

    return () => field.replaceChildren();
  }, []);

  return <div className="od-particle-field" ref={fieldRef} aria-hidden="true" />;
}

function TransactionList({rows,onSelect}:{rows:Transaction[];onSelect:()=>void}) {
 return <div className="od-table-wrap"><table className="od-table"><thead><tr><th>ДАТА</th><th>КОНТРАГЕНТ</th><th>НАЗНАЧЕНИЕ</th><th>СУММА</th><th>СТАТУС</th></tr></thead><tbody>{rows.map(t=><tr key={t.id} onClick={onSelect}><td className="od-date-cell">{t.date}</td><td className="od-party">{t.party}<small>{t.ref}</small></td><td className="od-note-cell">{t.note}</td><td className={t.amount>0?"od-amount od-in":"od-amount"}>{t.amount>0?"+":"−"}{fmt(t.amount)} <small>BYN</small></td><td><span className="od-state">{t.status}</span></td></tr>)}</tbody></table>{rows.length===0&&<div className="od-empty">Операций по этому запросу не найдено.</div>}</div>;
}
export default App;
