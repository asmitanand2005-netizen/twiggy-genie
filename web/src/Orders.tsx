import { useCallback, useEffect, useState } from "react";
import { call, type Order } from "./api";

const STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const NAMES: Record<string, string> = {
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Being cooked",
  OUT_FOR_DELIVERY: "On the way",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};

export default function Orders() {
  const [orders, setOrders] = useState<Order[] | null>(null);
  const [problem, setProblem] = useState("");

  const refresh = useCallback(async () => {
    try {
      setOrders(await call<Order[]>("/orders"));
      setProblem("");
    } catch (error) {
      setProblem((error as Error).message);
    }
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 20_000);
    return () => clearInterval(timer);
  }, [refresh]);

  const cancel = async (id: string) => {
    try {
      await call(`/orders/${id}/cancel`, "POST");
      await refresh();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };

  return (
    <div className="page">
      <h1>Your orders</h1>
      {problem && (
        <p role="alert" className="problem">
          {problem}
        </p>
      )}
      {orders?.length === 0 && <p className="quiet">No orders yet.</p>}
      <ul className="orders">
        {orders?.map((order) => {
          const stage = STAGES.indexOf(order.status);
          return (
            <li key={order.order_id}>
              <div className="order-head">
                <h2>{order.restaurant_name}</h2>
                <strong>₹{order.total}</strong>
              </div>
              <p>{order.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}</p>
              {stage >= 0 && (
                <div className="progress" aria-hidden="true">
                  {STAGES.map((name, n) => (
                    <span key={name} className={n <= stage ? "done" : ""} />
                  ))}
                </div>
              )}
              <p>
                <strong>{NAMES[order.status]}</strong>
                {order.minutes_left > 0 && `, about ${order.minutes_left} minutes left`}
              </p>
              <p className="quiet">
                {new Date(order.placed_at).toLocaleString("en-IN", {
                  dateStyle: "medium",
                  timeStyle: "short",
                })}{" "}
                · {order.order_id}
              </p>
              {order.can_cancel && (
                <button onClick={() => cancel(order.order_id)}>Cancel order</button>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
