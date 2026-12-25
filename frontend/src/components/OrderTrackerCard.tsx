import React, { useEffect, useState } from 'react';
import {
  Bike,
  CheckCircle2,
  ChefHat,
  Clock,
  MapPin,
  PackageCheck,
  Radio,
  Receipt,
  XCircle,
} from 'lucide-react';
import * as api from '../api/client';
import type { Order, OrderStatus } from '../types';

interface OrderTrackerCardProps {
  token: string;
  orderId: string;
  initialOrder?: Order;
  compact?: boolean;
  onOrderUpdated?: (order: Order) => void;
}

const STEPS: Array<{ status: OrderStatus; label: string; icon: React.ReactNode }> = [
  { status: 'PLACED', label: 'Placed', icon: <Receipt size={11} /> },
  { status: 'ACCEPTED', label: 'Accepted', icon: <CheckCircle2 size={11} /> },
  { status: 'PREPARING', label: 'Preparing', icon: <ChefHat size={11} /> },
  { status: 'OUT_FOR_DELIVERY', label: 'On the way', icon: <Bike size={11} /> },
  { status: 'DELIVERED', label: 'Delivered', icon: <PackageCheck size={11} /> },
];

export const OrderTrackerCard: React.FC<OrderTrackerCardProps> = ({
  token,
  orderId,
  initialOrder,
  compact = false,
  onOrderUpdated,
}) => {
  const [order, setOrder] = useState<Order | null>(initialOrder ?? null);
  const [live, setLive] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLive(true);
    setError(null);

    api
      .streamOrderStatus(
        token,
        orderId,
        (updated, isDone) => {
          setOrder(updated);
          onOrderUpdated?.(updated);
          if (isDone) setLive(false);
        },
        controller.signal,
      )
      .catch((err) => {
        if (controller.signal.aborted) return;
        setLive(false);
        setError(err instanceof Error ? err.message : 'Unable to stream order status.');
      });

    return () => {
      controller.abort();
      setLive(false);
    };
  }, [token, orderId]);

  const handleCancel = async () => {
    setCancelling(true);
    setError(null);
    try {
      const updated = await api.cancelOrder(token, orderId);
      setOrder(updated);
      setLive(false);
      onOrderUpdated?.(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not cancel order.');
    } finally {
      setCancelling(false);
    }
  };

  if (!order && !error) {
    return (
      <div className="tracker-card">
        <div style={{ fontSize: 12, color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: 6 }}>
          <Radio size={13} color="var(--emerald)" /> Connecting live order stream for <span className="mono">{orderId.slice(0, 8)}</span>...
        </div>
      </div>
    );
  }

  if (error && !order) {
    return <div className="error-banner">{error}</div>;
  }

  if (!order) return null;

  const isCancelled = order.status === 'CANCELLED';
  const isDelivered = order.status === 'DELIVERED';
  const currentIdx = STEPS.findIndex((s) => s.status === order.status);
  const etaRem =
    order.eta_remaining_minutes !== undefined ? order.eta_remaining_minutes : order.eta_minutes;

  return (
    <div className="tracker-card">
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 13.5, fontWeight: 700 }}>
            <span>{order.restaurant_name}</span>
            <span
              className={`pill ${
                isCancelled ? 'pill-rose' : isDelivered ? 'pill-emerald' : 'pill-accent'
              }`}
            >
              {live && !isCancelled && !isDelivered && (
                <Radio size={10} />
              )}
              {order.status.replace(/_/g, ' ')}
            </span>
          </div>
          <div className="mono" style={{ fontSize: 10.5, color: 'var(--text-dim)', marginTop: 2 }}>
            Order {order.id.slice(0, 8)} · ₹{order.total_amount}
          </div>
        </div>

        {!isCancelled && !isDelivered && (
          <div style={{ textAlign: 'right' }}>
            <div style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 13, fontWeight: 800, color: '#6ee7b7' }}>
              <Clock size={13} /> ~{etaRem} min left
            </div>
            {order.next_step_in_seconds !== undefined && (
              <div style={{ fontSize: 10, color: 'var(--text-dim)' }}>
                SSE live · next update ~{order.next_step_in_seconds}s
              </div>
            )}
          </div>
        )}
      </div>

      {isCancelled ? (
        <div className="error-banner" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <XCircle size={15} /> This order was cancelled.
        </div>
      ) : (
        <div className="tracker-steps">
          {STEPS.map((step, idx) => {
            const reached = idx <= currentIdx;
            const current = idx === currentIdx;
            return (
              <div
                key={step.status}
                className={`tracker-step ${reached ? 'reached' : ''} ${current ? 'current' : ''}`}
              >
                <div className="tracker-dot">{step.icon}</div>
                <span>{step.label}</span>
              </div>
            );
          })}
        </div>
      )}

      {!compact && order.items.length > 0 && (
        <div style={{ fontSize: 11.5, color: 'var(--text-muted)', display: 'flex', flexDirection: 'column', gap: 2 }}>
          {order.items.map((item) => (
            <div key={item.dish_id} style={{ display: 'flex', justifyContent: 'space-between' }}>
              <span>
                {item.quantity}× {item.dish_name} <span className="mono" style={{ fontSize: 10, color: 'var(--text-dim)' }}>[{item.dish_id}]</span>
              </span>
              <span>₹{item.line_total}</span>
            </div>
          ))}
        </div>
      )}

      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <span style={{ fontSize: 11, color: 'var(--text-dim)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
          <MapPin size={11} /> {order.delivery_address}
        </span>

        {order.can_cancel && !isCancelled && !isDelivered && (
          <button
            type="button"
            className="btn btn-danger btn-sm"
            disabled={cancelling}
            onClick={handleCancel}
          >
            {cancelling ? 'Cancelling...' : 'Cancel Order'}
          </button>
        )}
      </div>

      {error && <div className="error-banner">{error}</div>}
    </div>
  );
};
