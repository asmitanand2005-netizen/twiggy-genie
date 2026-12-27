import { type FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, call, chat, type Dish, type Message, type Profile, type Step } from "./api";
import DishCard from "./DishCard";
import { LiveOrder } from "./Orders";

const SAVED = "twiggy_chat"; // the conversation id, so a reload shows the same chat
const IDEAS = [
  "Something spicy under ₹300 in 30 minutes",
  "A light lunch for two",
  "A dessert under ₹200",
];
const NOTHING = { dishes: [], preview: null, order: null, trace: [] };

const DOING: Record<string, string> = {
  search_restaurants: "Searching restaurants",
  get_menu: "Reading the menu",
  add_to_cart: "Changing the cart",
  view_cart: "Looking at the cart",
  preview_order: "Working out the bill",
  place_order: "Placing the order",
  track_order: "Checking the order",
  cancel_order: "Cancelling the order",
};

export default function Chat(props: {
  profile: Profile;
  onCartChange: () => Promise<void>;
  reviewRequest: number;
}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [steps, setSteps] = useState<Step[]>([]); // of the turn that is running
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState("");
  const [problem, setProblem] = useState("");
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const id = localStorage.getItem(SAVED);
    if (!id) return;
    call<Message[]>(`/chat/${id}`)
      .then((saved) => setMessages((now) => (now.length ? now : saved)))
      .catch((error) => {
        if (error instanceof ApiError && error.status === 404) localStorage.removeItem(SAVED);
      });
  }, []);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages, steps, problem]);

  /** After a dropped connection: the server finishes the turn, so fetch what it said. */
  const recover = async () => {
    const id = localStorage.getItem(SAVED);
    if (!id) return false;
    for (let attempt = 0; attempt < 6; attempt++) {
      await new Promise((done) => setTimeout(done, 2500));
      const saved = await call<Message[]>(`/chat/${id}`).catch(() => null);
      if (saved) setMessages(saved);
      if (saved?.at(-1)?.role === "assistant") return saved.length > messages.length;
    }
    return false;
  };

  const turn = async (said: string, request: { message?: string; confirm?: string; review?: boolean }) => {
    if (busy) return;
    setBusy(true);
    setProblem("");
    setMessages((all) => [...all, { role: "user", text: said, ...NOTHING }]);
    let running: Step[] = [];
    try {
      const place = { conversation_id: localStorage.getItem(SAVED), seen: messages.length };
      await chat({ ...place, ...request }, (event) => {
        if (event.type === "conversation") localStorage.setItem(SAVED, event.conversation_id);
        if (event.type === "tool_start") running = [...running, event];
        // Rows are matched by call id, so results can finish in any order.
        if (event.type === "tool_end")
          running = running.some((s) => s.call_id === event.call_id)
            ? running.map((s) => (s.call_id === event.call_id ? event : s))
            : [...running, event];
        setSteps(running);
        if (event.type === "message")
          setMessages((all) => [...all, { ...event, role: "assistant", trace: running }]);
      });
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) localStorage.removeItem(SAVED);
      if (!(await recover())) setProblem((error as Error).message);
    }
    setSteps([]);
    setBusy(false);
    // After the reply is on screen, so a failure here cannot hide a receipt.
    props.onCartChange().catch(() => {});
  };

  // Starts at the current count, or a new visitor would get the last one's request.
  const lastRequest = useRef(props.reviewRequest);
  useEffect(() => {
    if (busy || props.reviewRequest === lastRequest.current) return;
    lastRequest.current = props.reviewRequest;
    turn("Review my order.", { review: true });
  });

  const add = async (dish: Dish) => {
    setProblem("");
    try {
      await call("/cart", "POST", { dish_id: dish.dish_id });
      await props.onCartChange();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const said = text.trim();
    if (!said || busy) return;
    setText("");
    turn(said, { message: said });
  };

  const startAgain = () => {
    localStorage.removeItem(SAVED);
    setMessages([]);
    setProblem("");
  };

  return (
    <div className="chat">
      <div className="messages" aria-live="polite">
        {messages.length === 0 && (
          <div className="empty">
            <h1>What do you feel like?</h1>
            <p>
              Ordering for {props.profile.city}
              {props.profile.allergens.length > 0 &&
                `, without ${props.profile.allergens.join(", ").replaceAll("_", " ")}`}
              .
            </p>
            <div className="chips">
              {IDEAS.map((idea) => (
                <button key={idea} className="chip" onClick={() => turn(idea, { message: idea })}>
                  {idea}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((message, n) => {
          const preview = message.preview;
          const waiting = n === messages.length - 1 && !busy;
          return (
            <article key={n} className={`${message.role} ${message.order ? "receipt" : ""}`}>
              <p className="text">{message.text}</p>
              {message.dishes.length > 0 && (
                <ul className="dishes">
                  {message.dishes.map((dish) => (
                    <DishCard key={dish.dish_id} dish={dish} busy={busy} onAdd={add} showRestaurant />
                  ))}
                </ul>
              )}
              {preview && waiting && (
                <button
                  className="primary"
                  onClick={() =>
                    turn("Yes, place this order.", { confirm: preview.confirmation_id })
                  }
                >
                  {preview.second_confirmation_reasons.length > 0 && preview.confirmation_stage === 1
                    ? `Yes, continue with ₹${preview.total}`
                    : `Yes, order for ₹${preview.total}`}
                </button>
              )}
              {message.order && <LiveOrder id={message.order.order_id} />}
              {message.trace.length > 0 && <Trace steps={message.trace} />}
            </article>
          );
        })}
        {busy && (
          <article className="assistant">
            <p className="text thinking">Genie is on it…</p>
            {steps.length > 0 && <Trace steps={steps} live />}
          </article>
        )}
        {problem && (
          <p role="alert" className="problem">
            {problem}
          </p>
        )}
        <div ref={end} />
      </div>
      <form onSubmit={submit} className="composer">
        <input
          aria-label="Message to Genie"
          placeholder="Tell Genie what you want"
          maxLength={1000}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <button className="primary" disabled={busy || !text.trim()}>
          Send
        </button>
        {messages.length > 0 && (
          <button type="button" className="link" disabled={busy} onClick={startAgain}>
            New chat
          </button>
        )}
      </form>
    </div>
  );
}

// What says most about a reply comes first. The other steps only lead up to it.
const TELLING = [
  "cancel_order",
  "place_order",
  "track_order",
  "search_restaurants",
  "add_to_cart",
  "preview_order",
];

/** The one step that sums up a closed list: a refusal, or the most telling step. */
function mostTelling(steps: Step[]): Step {
  const rank = (step: Step) => (step.refused ? -1 : (TELLING.indexOf(step.name) + 99) % 99);
  return steps.reduce((best, step) => (rank(step) <= rank(best) ? step : best));
}

/** What Genie did, in plain words. Closed, it is one line. The code is one click deeper. */
function Trace({ steps, live = false }: { steps: Step[]; live?: boolean }) {
  if (steps.length === 1 && !live) return <Row step={steps[0]} />;
  const rows = (
    <ol>
      {steps.map((step) => (
        <li key={step.call_id}>
          <Row step={step} />
        </li>
      ))}
    </ol>
  );
  if (live) return <div className="trace">{rows}</div>;
  return (
    <details className="trace">
      <summary>
        {mostTelling(steps).summary} <span className="count">{steps.length} steps</span>
      </summary>
      {rows}
    </details>
  );
}

/** One tool call. It opens to show exactly which tool ran and what it was given. */
function Row({ step }: { step: Step }) {
  if (!step.summary) return <p className="trace">{DOING[step.name] ?? step.name}…</p>;
  return (
    <details className={`trace ${step.refused ? "refused" : ""}`}>
      <summary>{step.summary}</summary>
      {step.detail && <p>{step.detail}</p>}
      <code>
        {step.name}({JSON.stringify(step.arguments).slice(1, -1)}) · {step.ms} ms
      </code>
    </details>
  );
}
