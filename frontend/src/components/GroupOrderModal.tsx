import React, { useEffect, useState } from 'react';
import { Check, Copy, Link2, Lock, Plus, Trash2, Users, X } from 'lucide-react';
import * as api from '../api/client';
import type { Dish, GroupOrder, RestaurantSummary } from '../types';
import { DishImage } from './DishImage';

interface GroupOrderModalProps {
  token: string;
  userCity: string;
  initialCode?: string | null;
  onClose: () => void;
  onGroupCheckedOut: (orderId: string) => void;
  onToast: (tone: 'success' | 'error', text: string) => void;
}

export const GroupOrderModal: React.FC<GroupOrderModalProps> = ({
  token,
  userCity,
  initialCode,
  onClose,
  onGroupCheckedOut,
  onToast,
}) => {
  const [group, setGroup] = useState<GroupOrder | null>(null);
  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([]);
  const [menuDishes, setMenuDishes] = useState<Dish[]>([]);
  const [selectedRestId, setSelectedRestId] = useState('');
  const [title, setTitle] = useState('Team Group Order');
  const [joinCode, setJoinCode] = useState(initialCode ?? '');
  const [copied, setCopied] = useState(false);
  const [hvChecked, setHvChecked] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api
      .searchRestaurants(token, { city: userCity, is_open: true, limit: 20 })
      .then((res) => {
        setRestaurants(res.restaurants);
        if (res.restaurants[0]) setSelectedRestId(res.restaurants[0].id);
      })
      .catch(() => {});
  }, [token, userCity]);

  useEffect(() => {
    if (initialCode) {
      handleJoin(initialCode);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialCode]);

  useEffect(() => {
    if (!group) {
      setMenuDishes([]);
      return;
    }
    api
      .getRestaurantMenu(token, group.restaurant_id, { only_safe: true })
      .then((m) => setMenuDishes(m.dishes))
      .catch(() => setMenuDishes([]));
  }, [token, group?.restaurant_id]);

  const handleCreate = async () => {
    if (!selectedRestId) return;
    setBusy(true);
    try {
      const g = await api.createGroupOrder(token, selectedRestId, title);
      setGroup(g);
      setHvChecked(false);
      onToast('success', `Group link created (${g.code})!`);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Failed to create group order.');
    } finally {
      setBusy(false);
    }
  };

  const handleJoin = async (codeOverride?: string) => {
    const target = (codeOverride ?? joinCode).trim();
    if (!target) return;
    setBusy(true);
    try {
      const g = await api.getGroupOrder(token, target);
      setGroup(g);
      setHvChecked(false);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Group order not found.');
    } finally {
      setBusy(false);
    }
  };

  const handleAddItem = async (dishId: string) => {
    if (!group) return;
    setBusy(true);
    try {
      const updated = await api.addGroupItem(token, group.code, dishId, 1);
      setGroup(updated);
      onToast('success', `Added ${dishId} to group cart!`);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Could not add dish.');
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveItem = async (itemId: number) => {
    if (!group) return;
    setBusy(true);
    try {
      const updated = await api.removeGroupItem(token, group.code, itemId);
      setGroup(updated);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Could not remove item.');
    } finally {
      setBusy(false);
    }
  };

  const handleCheckout = async () => {
    if (!group) return;
    if (group.requires_reconfirmation && !hvChecked) {
      onToast('error', 'Please confirm the > ₹2,000 group order checkbox first.');
      return;
    }
    setBusy(true);
    try {
      const done = await api.checkoutGroupOrder(
        token,
        group.code,
        group.requires_reconfirmation ? hvChecked : false,
      );
      setGroup(done);
      if (done.order_id) {
        onGroupCheckedOut(done.order_id);
      }
      onToast('success', `Group order placed (₹${done.combined_total})!`);
    } catch (err) {
      onToast('error', err instanceof Error ? err.message : 'Checkout failed.');
    } finally {
      setBusy(false);
    }
  };

  const shareUrl = group ? `${window.location.origin}${group.share_path}` : '';

  const copyLink = async () => {
    if (!shareUrl) return;
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      onToast('error', 'Copy failed — select and copy manually.');
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card"
        style={{ maxWidth: 680, maxHeight: '86vh', overflow: 'hidden', display: 'flex', flexDirection: 'column' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Users size={18} color="var(--accent)" />
            <h3 style={{ margin: 0, fontSize: 16 }}>Shared Group Order Link</h3>
          </div>
          <button type="button" className="btn btn-ghost btn-icon" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div style={{ overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 12, padding: '12px 18px 18px' }}>
          {!group ? (
            <>
              <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
                <strong style={{ fontSize: 13 }}>Create a new shareable group cart</strong>
                <input
                  className="input"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="Order title (e.g. Friday Team Lunch)"
                />
                <select
                  className="input"
                  value={selectedRestId}
                  onChange={(e) => setSelectedRestId(e.target.value)}
                >
                  {restaurants.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name} ({r.id}) · {r.cuisine}
                    </option>
                  ))}
                </select>
                <button type="button" className="btn btn-primary" disabled={busy || !selectedRestId} onClick={handleCreate}>
                  <Link2 size={14} /> Create Shareable Link
                </button>
              </div>

              <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
                <strong style={{ fontSize: 13 }}>Join an existing group by invite code</strong>
                <div style={{ display: 'flex', gap: 8 }}>
                  <input
                    className="input mono"
                    style={{ flex: 1 }}
                    value={joinCode}
                    onChange={(e) => setJoinCode(e.target.value)}
                    placeholder="grp_xxxxxxxx"
                  />
                  <button type="button" className="btn btn-emerald" disabled={busy || !joinCode.trim()} onClick={() => handleJoin()}>
                    Join
                  </button>
                </div>
              </div>
            </>
          ) : (
            <>
              <div style={{ border: '1px solid var(--border)', borderRadius: 10, padding: 10, display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <div>
                    <strong style={{ fontSize: 14 }}>{group.title}</strong>
                    <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                      {group.restaurant_name} ({group.restaurant_id}) · Code: <span className="mono">{group.code}</span>
                    </div>
                  </div>
                  <span className={`pill ${group.status === 'OPEN' ? 'pill-emerald' : 'pill-indigo'}`}>
                    {group.status}
                  </span>
                </div>
                <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                  <input className="input mono" readOnly value={shareUrl} style={{ fontSize: 11, flex: 1 }} />
                  <button type="button" className="btn btn-sm" onClick={copyLink}>
                    {copied ? <Check size={13} /> : <Copy size={13} />}
                    {copied ? 'Copied' : 'Copy link'}
                  </button>
                </div>
                <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                  Each member adds items safely checked against <strong>their own</strong> diet & allergens.
                </div>
              </div>

              {group.member_splits.length > 0 && (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  {group.member_splits.map((m) => (
                    <span key={m.user_id} className="pill pill-indigo">
                      {m.member_name}: {m.item_count} item{m.item_count > 1 ? 's' : ''} · ₹{m.subtotal}
                    </span>
                  ))}
                </div>
              )}

              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <strong style={{ fontSize: 12.5 }}>Group Cart ({group.item_count} items · ₹{group.combined_total})</strong>
                {group.items.length === 0 ? (
                  <div style={{ fontSize: 12, color: 'var(--text-dim)' }}>No items yet — add safe dishes below.</div>
                ) : (
                  group.items.map((it) => (
                    <div key={it.id} className="cart-item" style={{ padding: '7px 10px' }}>
                      <div className="cart-item-row">
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5 }}>
                          <DishImage
                            src={it.image_url}
                            alt={it.dish_name}
                            style={{ width: 34, height: 34, borderRadius: 6, flexShrink: 0 }}
                          />
                          <div>
                            <strong>{it.dish_name}</strong>{' '}
                            <span className="mono" style={{ fontSize: 10, color: 'var(--text-dim)' }}>({it.dish_id})</span>
                            <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                              Added by {it.member_name} · qty {it.quantity}
                            </div>
                          </div>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <strong>₹{it.line_total}</strong>
                          {group.status === 'OPEN' && (
                            <button
                              type="button"
                              className="btn btn-ghost btn-icon"
                              onClick={() => handleRemoveItem(it.id)}
                              disabled={busy}
                            >
                              <Trash2 size={12} />
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  ))
                )}
              </div>

              {group.status === 'OPEN' && menuDishes.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <strong style={{ fontSize: 12.5 }}>Your safe menu picks from {group.restaurant_name}</strong>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: 6, maxHeight: 170, overflowY: 'auto' }}>
                    {menuDishes.slice(0, 12).map((d) => (
                      <div key={d.dish_id} className="cart-item" style={{ padding: '7px 9px', gap: 4, overflow: 'hidden' }}>
                        <DishImage
                          src={d.image_url}
                          alt={d.name}
                          style={{ width: 'calc(100% + 18px)', height: 76, margin: '-7px -9px 3px -9px' }}
                        />
                        <div style={{ fontSize: 12, fontWeight: 700 }}>{d.name}</div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 11 }}>
                          <span className="mono" style={{ color: 'var(--text-dim)' }}>{d.dish_id} · ₹{d.price}</span>
                          <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => handleAddItem(d.dish_id)} style={{ padding: '2px 7px', fontSize: 11 }}>
                            <Plus size={11} /> Add
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {group.status === 'OPEN' && group.is_host && group.items.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8, paddingTop: 4 }}>
                  {group.requires_reconfirmation && (
                    <label style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 12, color: '#fde68a', fontWeight: 700, cursor: 'pointer' }}>
                      <input type="checkbox" checked={hvChecked} onChange={(e) => setHvChecked(e.target.checked)} />
                      <Lock size={13} /> Re-confirm placing ₹{group.combined_total} group order (&gt; ₹{group.high_value_threshold_inr})
                    </label>
                  )}
                  <button
                    type="button"
                    className="btn btn-emerald"
                    disabled={busy || (group.requires_reconfirmation && !hvChecked)}
                    onClick={handleCheckout}
                  >
                    Checkout Group Order (₹{group.combined_total})
                  </button>
                </div>
              )}

              {group.status === 'ORDERED' && group.order_id && (
                <div className="pill pill-emerald" style={{ alignSelf: 'flex-start' }}>
                  Order placed: {group.order_id.slice(0, 8)} — live SSE tracking active!
                </div>
              )}

              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setGroup(null)} style={{ alignSelf: 'flex-start' }}>
                ← Back to Create / Join
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
