import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  Clock,
  GitBranch,
  Lock,
  MapPin,
  Minus,
  Package,
  Plus,
  RefreshCw,
  ShoppingCart,
  Trash2,
  Users,
} from 'lucide-react';
import * as api from '../api/client';
import type { MultiCart, Order, SplitOrderPreview } from '../types';
import { DishImage } from './DishImage';
import { OrderTrackerCard } from './OrderTrackerCard';

interface CartPanelProps {
  token: string;
  multiCart: MultiCart | null;
  splitMode: boolean;
  onSplitModeChange: (enabled: boolean) => void;
  orders: Order[];
  activeTab: 'cart' | 'orders';
  onTabChange: (tab: 'cart' | 'orders') => void;
  onRefreshCart: () => Promise<void>;
  onOrdersPlaced: (orders: Order[], splitGroupId?: string | null) => void;
  onOrderUpdated: (order: Order) => void;
  onToast: (tone: 'success' | 'error', text: string) => void;
}

export const CartPanel: React.FC<CartPanelProps> = ({
  token,
  multiCart,
  splitMode,
  onSplitModeChange,
  orders,
  activeTab,
  onTabChange,
  onRefreshCart,
  onOrdersPlaced,
  onOrderUpdated,
  onToast,
}) => {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [splitPreview, setSplitPreview] = useState<SplitOrderPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [placing, setPlacing] = useState(false);
  const [peopleCount, setPeopleCount] = useState(5);
  const [hvChecks, setHvChecks] = useState<Record<string, boolean>>({});
  const [ttlSeconds, setTtlSeconds] = useState<number>(0);

  const carts = multiCart?.carts ?? [];
  const isMultiCart = carts.length > 1;
  const totalItems = multiCart?.total_item_count ?? 0;
  const combinedSubtotal = multiCart?.combined_subtotal ?? 0;
  const threshold = multiCart?.high_value_threshold_inr ?? 2000;
  const anyBulkCart = carts.some((c) => c.subtotal > threshold);

  const cartSignature = carts.map((c) => `${c.restaurant_id}:${c.subtotal}:${c.item_count}`).join('|');

  useEffect(() => {
    setSplitPreview(null);
    setHvChecks({});
  }, [cartSignature]);

  useEffect(() => {
    if (!splitPreview || splitPreview.previews.length === 0) return;
    const earliest = Math.min(...splitPreview.previews.map((p) => new Date(p.expires_at).getTime()));
    const calc = () => setTtlSeconds(Math.max(0, Math.floor((earliest - Date.now()) / 1000)));
    calc();
    const t = window.setInterval(calc, 1000);
    return () => window.clearInterval(t);
  }, [splitPreview]);

  const handleQty = async (dishId: string, nextQty: number) => {
    setBusyId(dishId);
    try {
      if (nextQty <= 0) await api.removeCartItem(token, dishId);
      else await api.updateCartItemQty(token, dishId, nextQty);
      await onRefreshCart();
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed to update quantity.');
    } finally {
      setBusyId(null);
    }
  };

  const handleClearRestaurant = async (restaurantId: string) => {
    setBusyId(`clear-${restaurantId}`);
    try {
      await api.clearRestaurantCart(token, restaurantId);
      await onRefreshCart();
      setSplitPreview(null);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed to clear restaurant cart.');
    } finally {
      setBusyId(null);
    }
  };

  const handleClearAll = async () => {
    setBusyId('clear-all');
    try {
      await api.clearCart(token);
      await onRefreshCart();
      setSplitPreview(null);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed to clear carts.');
    } finally {
      setBusyId(null);
    }
  };

  const handlePreview = async () => {
    setPreviewing(true);
    try {
      if (isMultiCart) {
        const p = await api.previewSplitOrders(token);
        setSplitPreview(p);
        setHvChecks({});
        const count = p.previews.reduce(
          (acc, pr) => acc + pr.items.reduce((s, it) => s + it.quantity, 0),
          0,
        );
        setPeopleCount(Math.max(2, Math.min(20, count || 4)));
      } else {
        const single = await api.previewOrder(token, carts[0]?.restaurant_id ?? undefined);
        setSplitPreview({
          order_count: 1,
          combined_total: single.total_amount,
          min_eta_minutes: single.eta_minutes,
          max_eta_minutes: single.eta_minutes,
          any_requires_reconfirmation: single.requires_reconfirmation,
          combined_requires_reconfirmation: single.requires_reconfirmation,
          high_value_threshold_inr: single.high_value_threshold_inr,
          delivery_address: single.delivery_address,
          previews: [single],
        });
        setHvChecks({});
        const count = single.items.reduce((acc, it) => acc + it.quantity, 0);
        setPeopleCount(Math.max(2, Math.min(20, count || 4)));
      }
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Unable to preview order(s).');
    } finally {
      setPreviewing(false);
    }
  };

  const allRequiredChecked = (splitPreview?.previews ?? []).every(
    (p) => !p.requires_reconfirmation || hvChecks[p.confirmation_id],
  );

  const handlePlaceOrders = async () => {
    if (!splitPreview) return;
    if (!allRequiredChecked) {
      onToast('error', 'Please confirm every > ₹2,000 order checkbox first.');
      return;
    }
    setPlacing(true);
    try {
      if (splitPreview.previews.length === 1) {
        const p = splitPreview.previews[0];
        const order = await api.placeOrder(
          token,
          p.confirmation_id,
          p.requires_reconfirmation ? Boolean(hvChecks[p.confirmation_id]) : false,
        );
        setSplitPreview(null);
        setHvChecks({});
        onOrdersPlaced([order], null);
        onTabChange('orders');
        onToast('success', `Order placed! Live tracking started (${order.id.slice(0, 8)}).`);
      } else {
        const res = await api.placeSplitOrders(
          token,
          splitPreview.previews.map((p) => ({
            confirmation_id: p.confirmation_id,
            high_value_confirmed: p.requires_reconfirmation
              ? Boolean(hvChecks[p.confirmation_id])
              : false,
          })),
        );
        setSplitPreview(null);
        setHvChecks({});
        onOrdersPlaced(res.orders, res.split_group_id);
        onTabChange('orders');
        onToast('success', `${res.order_count} split orders placed!`);
      }
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed to place order(s).');
    } finally {
      setPlacing(false);
    }
  };

  const latestActiveOrder =
    orders.find((o) => o.status !== 'DELIVERED' && o.status !== 'CANCELLED') ?? orders[0] ?? null;

  const formatTtl = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0, gap: 10 }}>
      <div className="panel-tabs">
        <button
          type="button"
          className={`panel-tab ${activeTab === 'cart' ? 'active' : ''}`}
          onClick={() => onTabChange('cart')}
        >
          <ShoppingCart size={15} /> Cart {totalItems > 0 ? `(${totalItems})` : ''}
        </button>
        <button
          type="button"
          className={`panel-tab ${activeTab === 'orders' ? 'active' : ''}`}
          onClick={() => onTabChange('orders')}
        >
          <Package size={15} /> Orders
        </button>
      </div>

      {activeTab === 'cart' ? (
        <>
          <div className="sidebar-scroll">
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
              <label
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 6,
                  fontSize: 11.5,
                  fontWeight: 700,
                  cursor: 'pointer',
                  color: splitMode || isMultiCart ? '#0369A1' : 'var(--text-muted)',
                }}
              >
                <input
                  type="checkbox"
                  checked={splitMode || isMultiCart}
                  disabled={isMultiCart}
                  onChange={(e) => onSplitModeChange(e.target.checked)}
                />
                <GitBranch size={12} /> Split Cart {isMultiCart ? `(${carts.length})` : ''}
              </label>
              <div style={{ display: 'flex', gap: 2 }}>
                <button type="button" className="btn btn-ghost btn-icon" onClick={onRefreshCart} title="Refresh">
                  <RefreshCw size={13} />
                </button>
                {totalItems > 0 && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-icon"
                    onClick={handleClearAll}
                    disabled={busyId === 'clear-all'}
                    title="Clear all carts"
                  >
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
            </div>

            {carts.length === 0 ? (
              <div style={{ textAlign: 'center', color: 'var(--text-muted)', padding: '24px 10px' }}>
                <ShoppingCart size={28} style={{ opacity: 0.4, marginBottom: 6 }} />
                <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text)' }}>Your cart is empty</div>
                <div style={{ fontSize: 12, marginTop: 3 }}>
                  Ask Twiggy Genie or browse Restaurants to add dishes.
                </div>
              </div>
            ) : (
              carts.map((cart) => {
                const rid = cart.restaurant_id ?? 'unknown';
                return (
                  <div key={rid} className="cart-card-group">
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: 13, fontWeight: 800, color: 'var(--text)' }}>
                          {cart.restaurant_name}
                        </div>
                        <div style={{ display: 'flex', gap: 5, marginTop: 3, flexWrap: 'wrap' }}>
                          <span className={`pill ${cart.is_open ? 'pill-emerald' : 'pill-rose'}`}>
                            {cart.is_open ? 'Open' : 'Closed'}
                          </span>
                          {cart.eta_minutes !== null && (
                            <span className="pill">
                              <Clock size={10} /> {cart.eta_minutes}m
                            </span>
                          )}
                        </div>
                      </div>
                      {isMultiCart && (
                        <button
                          type="button"
                          className="btn btn-ghost btn-icon"
                          disabled={busyId === `clear-${rid}`}
                          onClick={() => handleClearRestaurant(rid)}
                        >
                          <Trash2 size={12} />
                        </button>
                      )}
                    </div>

                    {cart.warnings.length > 0 && (
                      <div className="error-banner" style={{ fontSize: 11 }}>
                        {cart.warnings.map((w, i) => (
                          <div key={i}>{w}</div>
                        ))}
                      </div>
                    )}

                    {cart.items.map((item) => (
                      <div key={item.dish_id} className="cart-item">
                        <div className="cart-item-row" style={{ alignItems: 'flex-start' }}>
                          <div style={{ display: 'flex', gap: 9, minWidth: 0, alignItems: 'center' }}>
                            <DishImage
                              src={item.image_url}
                              alt={item.dish_name}
                              style={{ width: 52, height: 52, borderRadius: 10, flexShrink: 0 }}
                            />
                            <div style={{ minWidth: 0 }}>
                              <div style={{ fontSize: 13, fontWeight: 700, lineHeight: 1.25 }}>
                                {item.dish_name}
                              </div>
                              <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                                {cart.restaurant_name} · <span className="mono">{item.dish_id}</span>
                              </div>
                              <div className="qty-stepper" style={{ marginTop: 5 }}>
                                <button type="button" disabled={busyId === item.dish_id} onClick={() => handleQty(item.dish_id, item.quantity - 1)}>
                                  <Minus size={11} />
                                </button>
                                <span>{item.quantity}</span>
                                <button type="button" disabled={busyId === item.dish_id} onClick={() => handleQty(item.dish_id, item.quantity + 1)}>
                                  <Plus size={11} />
                                </button>
                              </div>
                            </div>
                          </div>
                          <div style={{ textAlign: 'right', flexShrink: 0 }}>
                            <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>₹{item.unit_price}</div>
                            <div style={{ fontSize: 13.5, fontWeight: 800, marginTop: 12 }}>₹{item.line_total}</div>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                );
              })
            )}

            {/* Bulk Order > ₹2,000 notice */}
            {anyBulkCart && !splitPreview && (
              <div className="bulk-box">
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 800 }}>
                  <Lock size={13} /> Above ₹{threshold} — 2-Step Confirm
                </div>
                <div className="bulk-breakdown">
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    <Users size={13} /> Split
                    <div className="qty-stepper">
                      <button type="button" onClick={() => setPeopleCount((p) => Math.max(2, p - 1))}>
                        <Minus size={10} />
                      </button>
                      <span>{peopleCount}</span>
                      <button type="button" onClick={() => setPeopleCount((p) => Math.min(30, p + 1))}>
                        <Plus size={10} />
                      </button>
                    </div>
                  </span>
                  <strong>₹{Math.ceil(combinedSubtotal / peopleCount)} / person</strong>
                </div>
              </div>
            )}

            {/* Preview Confirmation Cards */}
            {splitPreview && (
              <div className="bulk-box" style={{ background: splitPreview.any_requires_reconfirmation ? 'var(--yellow-soft)' : 'var(--blue-soft)', borderColor: splitPreview.any_requires_reconfirmation ? '#FCD34D' : '#BAE6FD' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <strong style={{ fontSize: 12.5 }}>
                    {splitPreview.order_count > 1 ? `${splitPreview.order_count} Split Orders Ready` : 'Order Preview Ready'}
                  </strong>
                  <span className="pill mono">TTL {formatTtl(ttlSeconds)}</span>
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: 4 }}>
                  <MapPin size={12} /> {splitPreview.delivery_address}
                </div>
                {splitPreview.previews.map((p) => (
                  <div key={p.confirmation_id} style={{ background: 'var(--bg)', borderRadius: 10, padding: 8, border: '1px solid var(--border)', display: 'flex', flexDirection: 'column', gap: 4 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontWeight: 700, fontSize: 12 }}>
                      <span>{p.restaurant_name}</span>
                      <span>₹{p.total_amount}</span>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5, color: 'var(--text-muted)' }}>
                      <span className="mono">{p.confirmation_id.slice(0, 12)}…</span>
                      <span>ETA ~{p.eta_minutes}m</span>
                    </div>
                    {p.requires_reconfirmation && (
                      <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, fontWeight: 700, color: '#92400E', cursor: 'pointer' }}>
                        <input
                          type="checkbox"
                          checked={Boolean(hvChecks[p.confirmation_id])}
                          onChange={(e) => setHvChecks((prev) => ({ ...prev, [p.confirmation_id]: e.target.checked }))}
                        />
                        <AlertTriangle size={12} /> Re-confirm ₹{p.total_amount} (&gt; ₹{p.high_value_threshold_inr})
                      </label>
                    )}
                  </div>
                ))}
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ width: '100%' }}
                  disabled={placing || ttlSeconds === 0 || !allRequiredChecked}
                  onClick={handlePlaceOrders}
                >
                  {placing
                    ? 'Placing...'
                    : ttlSeconds === 0
                      ? 'Expired — Re-preview'
                      : `Confirm & Place (₹${splitPreview.combined_total})`}
                </button>
              </div>
            )}

            {/* Totals & Primary Yellow CTA */}
            {totalItems > 0 && (
              <div className="cart-summary-box">
                <div className="cart-sum-row">
                  <span>Items ({totalItems})</span>
                  <strong>₹{combinedSubtotal}</strong>
                </div>
                <div className="cart-sum-row">
                  <span>Delivery Fee</span>
                  <span style={{ color: 'var(--mint-text)', fontWeight: 700 }}>Free</span>
                </div>
                <div className="cart-total-row">
                  <span>Total</span>
                  <span>₹{combinedSubtotal}</span>
                </div>
                {!splitPreview && (
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={previewing}
                    onClick={handlePreview}
                    style={{ width: '100%', padding: '11px 14px', borderRadius: 13, fontSize: 13.5 }}
                  >
                    {previewing
                      ? 'Validating guardrails...'
                      : isMultiCart
                        ? `Preview & Confirm ${carts.length} Orders`
                        : 'Preview & Confirm Order'}{' '}
                    <ArrowRight size={15} />
                  </button>
                )}
              </div>
            )}

            {/* Live Order Tracking Card pinned cleanly below Cart */}
            {latestActiveOrder && (
              <OrderTrackerCard
                key={`live-${latestActiveOrder.id}`}
                token={token}
                orderId={latestActiveOrder.id}
                initialOrder={latestActiveOrder}
                compact
                onOrderUpdated={onOrderUpdated}
              />
            )}
          </div>
        </>
      ) : (
        <div className="sidebar-scroll">
          {orders.length === 0 ? (
            <div style={{ textAlign: 'center', color: 'var(--text-muted)', padding: '32px 12px' }}>
              <Package size={30} style={{ opacity: 0.4, marginBottom: 8 }} />
              <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text)' }}>No orders yet</div>
              <div style={{ fontSize: 12, marginTop: 4 }}>
                Place an order to watch live SSE status updates right here!
              </div>
            </div>
          ) : (
            orders.map((order) => (
              <OrderTrackerCard
                key={order.id}
                token={token}
                orderId={order.id}
                initialOrder={order}
                onOrderUpdated={onOrderUpdated}
              />
            ))
          )}
        </div>
      )}
    </div>
  );
};
