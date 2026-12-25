import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Clock,
  Lock,
  MapPin,
  Minus,
  Package,
  Plus,
  RefreshCw,
  ShoppingBag,
  Trash2,
  Users,
} from 'lucide-react';
import * as api from '../api/client';
import type { Cart, Order, OrderPreview } from '../types';
import { OrderTrackerCard } from './OrderTrackerCard';

interface CartPanelProps {
  token: string;
  cart: Cart | null;
  orders: Order[];
  activeTab: 'cart' | 'orders';
  onTabChange: (tab: 'cart' | 'orders') => void;
  onCartChanged: (cart: Cart) => void;
  onRefreshCart: () => Promise<void>;
  onOrderPlaced: (order: Order) => void;
  onOrderUpdated: (order: Order) => void;
  onToast: (tone: 'success' | 'error', text: string) => void;
}

export const CartPanel: React.FC<CartPanelProps> = ({
  token,
  cart,
  orders,
  activeTab,
  onTabChange,
  onCartChanged,
  onRefreshCart,
  onOrderPlaced,
  onOrderUpdated,
  onToast,
}) => {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [preview, setPreview] = useState<OrderPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [placing, setPlacing] = useState(false);
  const [peopleCount, setPeopleCount] = useState(5);
  const [highValueChecked, setHighValueChecked] = useState(false);
  const [ttlSeconds, setTtlSeconds] = useState<number>(0);

  // Clear stale preview whenever cart subtotal/count changes
  useEffect(() => {
    setPreview(null);
    setHighValueChecked(false);
  }, [cart?.subtotal, cart?.item_count, cart?.restaurant_id]);

  // Countdown for confirmation_id TTL
  useEffect(() => {
    if (!preview) return;
    const calc = () => {
      const diff = Math.max(0, Math.floor((new Date(preview.expires_at).getTime() - Date.now()) / 1000));
      setTtlSeconds(diff);
    };
    calc();
    const t = window.setInterval(calc, 1000);
    return () => window.clearInterval(t);
  }, [preview]);

  const handleQty = async (dishId: string, nextQty: number) => {
    setBusyId(dishId);
    try {
      const updated =
        nextQty <= 0
          ? await api.removeCartItem(token, dishId)
          : await api.updateCartItemQty(token, dishId, nextQty);
      onCartChanged(updated);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed to update quantity.');
    } finally {
      setBusyId(null);
    }
  };

  const handleClear = async () => {
    setBusyId('clear');
    try {
      const updated = await api.clearCart(token);
      onCartChanged(updated);
      setPreview(null);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed to clear cart.');
    } finally {
      setBusyId(null);
    }
  };

  const handlePreview = async () => {
    setPreviewing(true);
    try {
      const p = await api.previewOrder(token);
      setPreview(p);
      setHighValueChecked(false);
      // Pick a sensible default team size for bulk breakdown
      const totalItems = p.items.reduce((acc, it) => acc + it.quantity, 0);
      setPeopleCount(Math.max(2, Math.min(20, totalItems || 4)));
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Unable to preview order.');
    } finally {
      setPreviewing(false);
    }
  };

  const handlePlaceOrder = async () => {
    if (!preview) return;
    if (preview.requires_reconfirmation && !highValueChecked) {
      onToast('error', 'Please confirm the > ₹2,000 bulk order checkbox first.');
      return;
    }
    setPlacing(true);
    try {
      const order = await api.placeOrder(
        token,
        preview.confirmation_id,
        preview.requires_reconfirmation ? highValueChecked : false,
      );
      setPreview(null);
      setHighValueChecked(false);
      onOrderPlaced(order);
      onTabChange('orders');
      onToast('success', `Order placed! Live SSE tracking started (${order.id.slice(0, 8)}).`);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed to place order.');
    } finally {
      setPlacing(false);
    }
  };

  const itemCount = cart?.item_count ?? 0;
  const subtotal = cart?.subtotal ?? 0;
  const isBulkCart = subtotal > 2000;
  const activeOrdersCount = orders.filter(
    (o) => o.status !== 'DELIVERED' && o.status !== 'CANCELLED',
  ).length;

  const formatTtl = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
      <div className="panel-tabs">
        <button
          type="button"
          className={`panel-tab ${activeTab === 'cart' ? 'active' : ''}`}
          onClick={() => onTabChange('cart')}
        >
          <ShoppingBag size={14} /> Cart {itemCount > 0 ? `(${itemCount})` : ''}
        </button>
        <button
          type="button"
          className={`panel-tab ${activeTab === 'orders' ? 'active' : ''}`}
          onClick={() => onTabChange('orders')}
        >
          <Package size={14} /> Orders {activeOrdersCount > 0 ? `(${activeOrdersCount} live)` : orders.length > 0 ? `(${orders.length})` : ''}
        </button>
      </div>

      {activeTab === 'cart' ? (
        <>
          <div className="sidebar-scroll">
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-muted)' }}>
                {cart?.restaurant_name ? (
                  <>
                    {cart.restaurant_name}{' '}
                    <span className="mono" style={{ fontSize: 10.5 }}>({cart.restaurant_id})</span>
                  </>
                ) : (
                  'Live Cart (auto-syncs with MCP)'
                )}
              </span>
              <div style={{ display: 'flex', gap: 4 }}>
                <button
                  type="button"
                  className="btn btn-ghost btn-icon"
                  onClick={onRefreshCart}
                  title="Refresh cart"
                >
                  <RefreshCw size={13} />
                </button>
                {itemCount > 0 && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-icon"
                    onClick={handleClear}
                    disabled={busyId === 'clear'}
                    title="Clear cart"
                  >
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
            </div>

            {cart?.restaurant_id && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                <span className={`pill ${cart.is_open ? 'pill-emerald' : 'pill-rose'}`}>
                  {cart.is_open ? 'Open' : 'Closed'}
                </span>
                {cart.is_late_night && <span className="pill pill-indigo">🌙 18:00-02:00</span>}
                {cart.eta_minutes !== null && (
                  <span className="pill">
                    <Clock size={11} /> ~{cart.eta_minutes}m ETA
                  </span>
                )}
              </div>
            )}

            {cart?.warnings && cart.warnings.length > 0 && (
              <div className="error-banner" style={{ fontSize: 11.5 }}>
                {cart.warnings.map((w, i) => (
                  <div key={i}>{w}</div>
                ))}
              </div>
            )}

            {!cart || cart.items.length === 0 ? (
              <div style={{ margin: 'auto', textAlign: 'center', color: 'var(--text-dim)', padding: '32px 12px' }}>
                <ShoppingBag size={30} style={{ opacity: 0.45, marginBottom: 8 }} />
                <div style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--text-muted)' }}>
                  Your cart is empty
                </div>
                <div style={{ fontSize: 12, marginTop: 4 }}>
                  Ask Genie to find dishes or click <strong>Add</strong> on any dish card to sync live.
                </div>
              </div>
            ) : (
              cart.items.map((item) => (
                <div key={item.dish_id} className="cart-item">
                  <div className="cart-item-row">
                    <div style={{ display: 'flex', gap: 6, minWidth: 0 }}>
                      <span className={`veg-dot ${item.veg_type}`} style={{ marginTop: 4 }} />
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: 13, fontWeight: 700, lineHeight: 1.25 }}>
                          {item.dish_name}
                        </div>
                        <div className="mono" style={{ fontSize: 10.5, color: 'var(--text-dim)' }}>
                          {item.dish_id} · ₹{item.unit_price} each
                        </div>
                      </div>
                    </div>
                    <span style={{ fontSize: 13, fontWeight: 800 }}>₹{item.line_total}</span>
                  </div>

                  {item.safety_issues.length > 0 && (
                    <div style={{ fontSize: 11, color: '#fda4af' }}>
                      ⚠ {item.safety_issues[0]}
                    </div>
                  )}

                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                    <div style={{ fontSize: 10.5, color: 'var(--text-muted)' }}>
                      {item.jain_friendly ? 'Jain · ' : ''}Spice {item.spice_level}/5
                      {item.allergens.length > 0 ? ` · ${item.allergens.join(', ')}` : ''}
                    </div>
                    <div className="qty-stepper">
                      <button
                        type="button"
                        disabled={busyId === item.dish_id}
                        onClick={() => handleQty(item.dish_id, item.quantity - 1)}
                        aria-label="Decrease quantity"
                      >
                        <Minus size={12} />
                      </button>
                      <span>{item.quantity}</span>
                      <button
                        type="button"
                        disabled={busyId === item.dish_id}
                        onClick={() => handleQty(item.dish_id, item.quantity + 1)}
                        aria-label="Increase quantity"
                      >
                        <Plus size={12} />
                      </button>
                    </div>
                  </div>
                </div>
              ))
            )}

            {/* Live Bulk-Order (> ₹2,000) preview breakdown inside cart */}
            {isBulkCart && !preview && (
              <div className="bulk-box">
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontWeight: 700, color: '#fde68a' }}>
                  <Lock size={14} /> Bulk Order (&gt; ₹2,000) — 2-Step Confirm
                </div>
                <div style={{ color: 'var(--text-muted)', fontSize: 11.5 }}>
                  This order exceeds ₹2,000 and will require explicit re-confirmation before placing.
                </div>
                <div className="bulk-breakdown">
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12 }}>
                    <Users size={13} /> Split between
                    <div className="qty-stepper" style={{ marginLeft: 4 }}>
                      <button type="button" onClick={() => setPeopleCount((p) => Math.max(2, p - 1))}>
                        <Minus size={11} />
                      </button>
                      <span>{peopleCount}</span>
                      <button type="button" onClick={() => setPeopleCount((p) => Math.min(30, p + 1))}>
                        <Plus size={11} />
                      </button>
                    </div>
                  </span>
                  <strong style={{ color: '#fde68a' }}>
                    ₹{Math.ceil(subtotal / peopleCount)} / person
                  </strong>
                </div>
              </div>
            )}

            {/* Preview Confirmation Card */}
            {preview && (
              <div
                className={preview.requires_reconfirmation ? 'bulk-box' : 'tracker-card'}
                style={{ borderColor: preview.requires_reconfirmation ? 'rgba(245,158,11,0.55)' : 'var(--accent)' }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                  <span style={{ fontWeight: 800, fontSize: 13, display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                    {preview.requires_reconfirmation ? <Lock size={14} color="#fbbf24" /> : null}
                    Order Preview Ready
                  </span>
                  <span className="pill mono" style={{ fontSize: 10 }}>
                    TTL {formatTtl(ttlSeconds)}
                  </span>
                </div>

                <div style={{ fontSize: 11.5, color: 'var(--text-muted)', display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <div>
                    <span className="mono" style={{ color: 'var(--accent-hover)' }}>
                      conf_id: {preview.confirmation_id.slice(0, 14)}…
                    </span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                    <MapPin size={12} /> {preview.delivery_address} <span style={{ color: '#6ee7b7' }}>(DB locked)</span>
                  </div>
                  <div>
                    Total: <strong style={{ color: 'var(--text)' }}>₹{preview.total_amount}</strong> · ETA ~{preview.eta_minutes} min
                  </div>
                </div>

                {preview.requires_reconfirmation && (
                  <>
                    <div className="bulk-breakdown">
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 11.5 }}>
                        <Users size={13} /> People
                        <div className="qty-stepper" style={{ marginLeft: 2 }}>
                          <button type="button" onClick={() => setPeopleCount((p) => Math.max(2, p - 1))}>
                            <Minus size={11} />
                          </button>
                          <span>{peopleCount}</span>
                          <button type="button" onClick={() => setPeopleCount((p) => Math.min(30, p + 1))}>
                            <Plus size={11} />
                          </button>
                        </div>
                      </span>
                      <strong style={{ color: '#fde68a', fontSize: 13 }}>
                        ₹{Math.ceil(preview.total_amount / peopleCount)} / person
                      </strong>
                    </div>

                    <div style={{ fontSize: 11, color: '#fde68a', display: 'flex', alignItems: 'flex-start', gap: 5 }}>
                      <AlertTriangle size={13} style={{ flexShrink: 0, marginTop: 1 }} />
                      <span>
                        Exceeds ₹{preview.high_value_threshold_inr.toLocaleString('en-IN')} threshold.
                        Second explicit confirmation is enforced by backend code (`high_value_confirmed=true`).
                      </span>
                    </div>

                    <label style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 12, fontWeight: 700, cursor: 'pointer' }}>
                      <input
                        type="checkbox"
                        checked={highValueChecked}
                        onChange={(e) => setHighValueChecked(e.target.checked)}
                      />
                      I re-confirm placing ₹{preview.total_amount} order
                    </label>
                  </>
                )}

                <button
                  type="button"
                  className="btn btn-emerald"
                  onClick={handlePlaceOrder}
                  disabled={placing || ttlSeconds === 0 || (preview.requires_reconfirmation && !highValueChecked)}
                  style={{ width: '100%' }}
                >
                  {placing
                    ? 'Placing order...'
                    : ttlSeconds === 0
                      ? 'Expired — Re-preview'
                      : `Confirm & Place Order (₹${preview.total_amount})`}
                </button>
              </div>
            )}
          </div>

          {itemCount > 0 && (
            <div className="cart-footer">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 14 }}>
                <span style={{ color: 'var(--text-muted)', fontWeight: 600 }}>Subtotal</span>
                <strong style={{ fontSize: 17 }}>₹{subtotal}</strong>
              </div>
              {!preview && (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={previewing}
                  onClick={handlePreview}
                  style={{ width: '100%', padding: '10px 14px' }}
                >
                  {previewing ? 'Validating cart & guardrails...' : 'Preview Order (Mint confirmation_id)'}
                </button>
              )}
            </div>
          )}
        </>
      ) : (
        <div className="sidebar-scroll">
          {orders.length === 0 ? (
            <div style={{ margin: 'auto', textAlign: 'center', color: 'var(--text-dim)', padding: '32px 12px' }}>
              <Package size={30} style={{ opacity: 0.45, marginBottom: 8 }} />
              <div style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--text-muted)' }}>
                No orders yet
              </div>
              <div style={{ fontSize: 12, marginTop: 4 }}>
                Place an order to watch live SSE status updates right here and in chat!
              </div>
            </div>
          ) : (
            orders.map((order) => (
              <OrderTrackerCard
                key={order.id}
                token={token}
                orderId={order.id}
                initialOrder={order}
                compact
                onOrderUpdated={onOrderUpdated}
              />
            ))
          )}
        </div>
      )}
    </div>
  );
};
