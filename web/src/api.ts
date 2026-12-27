// Everything the site says to the server. The types match app/schemas.py.

export type Dish = {
  dish_id: string;
  name: string;
  restaurant_id: string;
  restaurant_name: string;
  veg_type: "veg" | "egg" | "nonveg";
  spice_level: number;
  allergens: string[];
  price: number;
  rating: number;
  eta_minutes: number;
};

export type Restaurant = {
  restaurant_id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  description: string;
  is_open: boolean;
  matching_dish_count: number;
  top_dishes: Dish[];
};

export type Menu = {
  restaurant: Restaurant;
  dishes: Dish[];
  hidden_dish_count: number;
  warnings: string[];
};

export type Cart = {
  restaurant_name: string | null;
  items: { dish_id: string; name: string; price: number; quantity: number; line_total: number }[];
  delivery_fee: number;
  total: number;
  eta_minutes: number | null;
  max_total: number | null;
  exclude_allergens: string[];
  guests: { person: string; diet: string; allergens: string[] }[];
  share_per_person: number | null;
  warnings: string[];
};

export type Preview = Cart & {
  confirmation_id: string;
  address: string;
  confirmation_stage: number;
  second_confirmation_reasons: string[];
};

export type Order = {
  order_id: string;
  status: string;
  restaurant_name: string;
  items: { dish_id: string; name: string; price: number; quantity: number }[];
  total: number;
  placed_at: string;
  minutes_left: number;
  can_cancel: boolean;
};

export type Ideas = {
  weather: { sky: string; celsius: number } | null;
  ideas: string[];
};

export type Profile = {
  email: string;
  diet: string;
  allergens: string[];
  budget: number | null;
  city: string;
  address: string;
};

export type Step = {
  call_id: string;
  name: string;
  arguments: Record<string, unknown>;
  ok?: boolean; // missing while the call is still running
  ms?: number;
  summary?: string; // one plain sentence
  refused?: boolean;
  detail?: string;
};

export type Message = {
  role: "user" | "assistant";
  text: string;
  dishes: Dish[];
  preview: Preview | null;
  order: { order_id: string } | null;
  trace: Step[];
};

type ChatEvent =
  | { type: "conversation"; conversation_id: string }
  | ({ type: "tool_start" } & Step)
  | ({ type: "tool_end" } & Step)
  | ({ type: "message" } & Omit<Message, "role" | "trace">)
  | { type: "done" };

const TOKEN = "twiggy_token";
export const getToken = () => localStorage.getItem(TOKEN);
export const setToken = (token: string | null) =>
  token ? localStorage.setItem(TOKEN, token) : localStorage.removeItem(TOKEN);

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function send(
  path: string,
  method: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<Response> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let reply: Response;
  try {
    reply = await fetch(`/api${path}`, {
      method,
      headers,
      signal,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Could not reach Twiggy. Check your connection and try again.", 0);
  }
  if (!reply.ok) {
    const problem = await reply.json().catch(() => null);
    const first = Array.isArray(problem?.detail) ? problem.detail[0] : null;
    const message =
      problem?.message ??
      (first ? `${first.loc?.at(-1)}: ${first.msg}` : problem?.detail) ??
      "Something went wrong on our side. Please try again.";
    throw new ApiError(message, reply.status);
  }
  return reply;
}

export async function call<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  return (await send(path, method, body)).json();
}

/** Reads a stream of server-sent events, one JSON object each, until it ends or drops. */
async function readEvents<T>(reply: Response, onEvent: (event: T) => void): Promise<void> {
  const reader = reply.body!.pipeThrough(new TextDecoderStream()).getReader();
  let waiting = "";
  for (;;) {
    const { value, done } = await reader.read().catch(() => ({ value: "", done: true }));
    if (done) return;
    const parts = (waiting + value).split("\n\n");
    waiting = parts.pop()!; // the last part may be cut off in the middle
    for (const part of parts) onEvent(JSON.parse(part.slice("data: ".length)) as T);
  }
}

/** The server sends the order now, and again whenever its status changes. */
export async function followOrder(
  id: string,
  onChange: (order: Order) => void,
  signal: AbortSignal,
): Promise<void> {
  await readEvents(await send(`/orders/${id}/events`, "GET", undefined, signal), onChange);
}

/** One chat turn. Calls onEvent as each server-sent event arrives. */
export async function chat(
  body: {
    conversation_id: string | null;
    seen: number; // how many messages are on screen
    message?: string;
    confirm?: string;
    review?: boolean;
  },
  onEvent: (event: ChatEvent) => void,
): Promise<void> {
  const reply = await send("/chat", "POST", body);
  let finished = false;
  await readEvents<ChatEvent>(reply, (event) => {
    finished ||= event.type === "message";
    onEvent(event);
  });
  if (!finished) throw new ApiError("The connection dropped. Check your cart, then ask again.", 0);
}
