import React, { useEffect, useState } from 'react';
import {
  Bike,
  Check,
  MapPin,
  Radio,
  XCircle,
} from 'lucide-react';
import * as api from '../api/client';
import type { Order, OrderStatus } from '../types';
import { DishImage } from './DishImage';

interface OrderTrackerCardProps {
  token: string;
  orderId: string;
  initialOrder?: Order;
  compact?: boolean;
  onOrderUpdated?: (order: Order) => void;
}

const STEPS: Array<{ status: OrderStatus; label: string }> = [
  { status: 'PLACED', label: 'Order Placed' },
  { status: 'ACCEPTED', label: 'Accepted by Restaurant' },
  { status: 'PREPARING', label: 'Preparing' },
  { status: 'OUT_FOR_DELIVERY', label: 'Out for Delivery' },
  { status: 'DELIVERED', label: 'Delivered' },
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
          <Radio size={13} color="#16A34A" /> Connecting live stream ({orderId.slice(0, 8)})...
        </div>
      </div>
    );
  }

  if (error && !order) return <div className="error-banner">{error}</div>;
  if (!order) return null;

  const isCancelled = order.status === 'CANCELLED';
  const isDelivered = order.status === 'DELIVERED';
  const currentIdx = STEPS.findIndex((s) => s.status === order.status);
  const etaRem =
    order.eta_remaining_minutes !== undefined ? order.eta_remaining_minutes : order.eta_minutes;

  return (
    <div className="tracker-card">
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
        <strong style={{ fontSize: 14 }}>Live Order Tracking</strong>
        <span className={`pill ${isCancelled ? 'pill-rose' : isDelivered ? 'pill-emerald' : 'pill-emerald'}`}>
          {!isCancelled && !isDelivered && live ? '● Live' : order.status.replace(/_/g, ' ')}
        </span>
      </div>

      <div style={{ fontSize: 11.5, color: 'var(--text-muted)', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
        <span>
          <strong>{order.restaurant_name}</strong> · ₹{order.total_amount}
        </span>
        {order.split_group_id && (
          <span className="pill pill-indigo mono" style={{ fontSize: 9.5 }}>
            Split #{order.split_group_id.slice(0, 5)}
          </span>
        )}
      </div>

      {isCancelled ? (
        <div className="error-banner" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <XCircle size={15} /> This order was cancelled.
        </div>
      ) : (
        <div className="tracker-vsteps">
          {STEPS.map((step, idx) => {
            const reached = idx <= currentIdx;
            const current = idx === currentIdx;
            return (
              <div key={step.status} className={`tracker-vstep ${reached ? 'reached' : ''} ${current ? 'current' : ''}`}>
                <span className="tracker-vdot">{reached ? <Check size={11} /> : null}</span>
                <span>{step.label}</span>
              </div>
            );
          })}
        </div>
      )}

      {!compact && order.items.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 5, fontSize: 11.5, paddingTop: 4, borderTop: '1px solid var(--border)' }}>
          {order.items.map((item) => (
            <div key={item.dish_id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 7, minWidth: 0 }}>
                <DishImage src={item.image_url} alt={item.dish_name} style={{ width: 28, height: 28, borderRadius: 6, flexShrink: 0 }} />
                <span>
                  {item.quantity}× {item.dish_name}
                </span>
              </span>
              <strong>₹{item.line_total}</strong>
            </div>
          ))}
        </div>
      )}

      {!isCancelled && !isDelivered && (
        <div className="tracker-eta-bar">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <Bike size={15} color="#0284C7" /> Estimated Delivery
          </span>
          <span>{etaRem} – {etaRem + 5} min</span>
        </div>
      )}

      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <span style={{ fontSize: 11, color: 'var(--text-muted)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
          <MapPin size={11} /> {order.delivery_address}
        </span>
        {order.can_cancel && !isCancelled && !isDelivered && (
          <button type="button" className="btn btn-danger btn-sm" disabled={cancelling} onClick={handleCancel}>
            {cancelling ? 'Cancelling...' : 'Cancel'}
          </button>
        )}
      </div>
    </div>
  );
};
