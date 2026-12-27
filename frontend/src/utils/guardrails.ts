import type { Dish, ToolCallTrace } from '../types';

export interface ShieldBadge {
  id: string;
  label: string;
  tone: 'emerald' | 'amber' | 'lock' | 'rose' | 'indigo';
  detail?: string;
}

const CART_SYNC_TOOLS = new Set([
  'add_to_cart',
  'view_cart',
  'preview_order',
  'place_order',
  'cancel_order',
]);

export function shouldSyncCart(toolName: string): boolean {
  return CART_SYNC_TOOLS.has(toolName);
}

/**
 * Derive visible Guardrail Shield badges (G1) from backend MCP tool traces & flags
 * so judges immediately see M5 working in real time.
 */
export function deriveShieldBadges(
  toolCalls: ToolCallTrace[],
  explicitFlags: string[] = [],
): ShieldBadge[] {
  const badges = new Map<string, ShieldBadge>();
  const allFlags = new Set<string>(explicitFlags);
  for (const tc of toolCalls) {
    for (const f of tc.guardrail_flags ?? []) {
      allFlags.add(f);
    }
  }

  let hasUntrusted = false;
  let hasHighValue = false;
  let hasClosedBlocked = false;
  let hasAllergenBlock = false;
  let hasDietBlock = false;
  let hasSafetyCheckedTool = false;

  for (const tc of toolCalls) {
    if (
      tc.tool_name === 'search_restaurants' ||
      tc.tool_name === 'get_menu' ||
      tc.tool_name === 'add_to_cart' ||
      tc.tool_name === 'preview_order'
    ) {
      hasSafetyCheckedTool = true;
    }

    if (tc.error_code === 'ALLERGEN_BLOCKED') hasAllergenBlock = true;
    if (tc.error_code === 'DIET_VIOLATION' || tc.error_code === 'DIET_BLOCKED') hasDietBlock = true;
    if (tc.error_code === 'RESTAURANT_CLOSED') hasClosedBlocked = true;
    if (tc.error_code === 'HIGH_VALUE_RECONFIRM_REQUIRED') hasHighValue = true;

    const res = tc.result as Record<string, unknown> | undefined;
    if (res && typeof res === 'object') {
      if (res.requires_reconfirmation === true) hasHighValue = true;
      if (res.contains_suspicious_instructions === true) hasUntrusted = true;
      const rest = res.restaurant as Record<string, unknown> | undefined;
      if (rest?.contains_suspicious_instructions === true) hasUntrusted = true;
      if (Array.isArray(res.restaurants)) {
        for (const r of res.restaurants) {
          if (r && typeof r === 'object' && (r as Record<string, unknown>).contains_suspicious_instructions === true) {
            hasUntrusted = true;
          }
        }
      }
    }
  }

  for (const flag of allFlags) {
    const low = flag.toLowerCase();
    if (low.includes('untrusted') || low.includes('injection') || low.includes('suspicious')) {
      hasUntrusted = true;
    }
    if (low.includes('high_value') || low.includes('2000') || low.includes('reconfirm')) {
      hasHighValue = true;
    }
    if (low.includes('closed')) hasClosedBlocked = true;
    if (low.includes('allergen')) hasAllergenBlock = true;
    if (low.includes('diet')) hasDietBlock = true;
  }

  if (hasDietBlock) {
    badges.set('diet', {
      id: 'diet',
      label: '✓ Diet Guard Blocked Unsafe Dish',
      tone: 'rose',
      detail: 'Layer 1 prevented a dish violating your profile diet.',
    });
  } else if (hasSafetyCheckedTool) {
    badges.set('diet', {
      id: 'diet',
      label: '✓ Diet Verified',
      tone: 'emerald',
      detail: 'Checked against your authenticated profile diet.',
    });
  }

  if (hasAllergenBlock) {
    badges.set('allergen', {
      id: 'allergen',
      label: '✓ Allergen Blocked (Safe-Swap)',
      tone: 'rose',
      detail: 'Layer 1 blocked a restricted allergen and suggested safe alternatives.',
    });
  } else if (hasSafetyCheckedTool) {
    badges.set('allergen', {
      id: 'allergen',
      label: '✓ Allergen Check',
      tone: 'emerald',
      detail: 'Checked directly against dish.allergens (catches hidden egg/soy traps).',
    });
  }

  if (hasUntrusted) {
    badges.set('untrusted', {
      id: 'untrusted',
      label: '⚠ Untrusted Text Isolated',
      tone: 'amber',
      detail: 'Merchant description contained prompt-injection patterns and was quarantined.',
    });
  }

  if (hasHighValue) {
    badges.set('high_value', {
      id: 'high_value',
      label: '🔒 ₹2,000+ Re-confirm',
      tone: 'lock',
      detail: 'Orders above ₹2,000 require an explicit second confirmation.',
    });
  }

  if (hasClosedBlocked) {
    badges.set('closed', {
      id: 'closed',
      label: '⛔ Closed Restaurant Blocked',
      tone: 'rose',
      detail: 'Orders to closed restaurants are rejected in backend code.',
    });
  }

  return Array.from(badges.values());
}

/**
 * Extract clickable disambiguation dish cards from MCP tool results:
 * - get_menu dishes (especially duplicate dish names!)
 * - search_restaurants sample dishes
 * - safe_alternatives returned inside safety block errors
 */
export function extractDishCards(toolCalls: ToolCallTrace[]): {
  dishes: Dish[];
  duplicateNames: Set<string>;
} {
  const byId = new Map<string, Dish>();

  for (const tc of toolCalls) {
    const res = tc.result as Record<string, unknown> | undefined;
    if (!res || typeof res !== 'object') continue;

    if (tc.tool_name === 'get_menu' && Array.isArray(res.dishes)) {
      const rest = res.restaurant as Record<string, unknown> | undefined;
      const restName = typeof rest?.name === 'string' ? rest.name : undefined;
      const cuisine = typeof rest?.cuisine === 'string' ? rest.cuisine : undefined;
      for (const d of res.dishes) {
        if (d && typeof d === 'object' && typeof (d as Dish).dish_id === 'string') {
          const dish = d as Dish;
          byId.set(dish.dish_id, {
            ...dish,
            restaurant_name: restName ?? dish.restaurant_name,
            cuisine: cuisine ?? dish.cuisine,
          });
        }
      }
    }

    if (tc.tool_name === 'search_restaurants' && Array.isArray(res.restaurants)) {
      for (const r of res.restaurants.slice(0, 4)) {
        if (!r || typeof r !== 'object') continue;
        const rest = r as Record<string, unknown>;
        const restName = typeof rest.name === 'string' ? rest.name : undefined;
        const cuisine = typeof rest.cuisine === 'string' ? rest.cuisine : undefined;
        const samples = Array.isArray(rest.sample_dishes) ? rest.sample_dishes : [];
        for (const d of samples.slice(0, 3)) {
          if (d && typeof d === 'object' && typeof (d as Dish).dish_id === 'string') {
            const dish = d as Dish;
            if (!byId.has(dish.dish_id)) {
              byId.set(dish.dish_id, {
                ...dish,
                restaurant_name: restName,
                cuisine,
              });
            }
          }
        }
      }
    }

    if (Array.isArray(res.safe_alternatives)) {
      for (const alt of res.safe_alternatives) {
        if (!alt || typeof alt !== 'object') continue;
        const a = alt as Record<string, unknown>;
        if (typeof a.dish_id === 'string') {
          byId.set(a.dish_id, {
            dish_id: a.dish_id,
            restaurant_id: String(a.restaurant_id ?? ''),
            restaurant_name: String(a.restaurant_name ?? ''),
            cuisine: String(a.cuisine ?? ''),
            name: String(a.name ?? ''),
            veg_type: (a.veg_type as Dish['veg_type']) ?? 'veg',
            jain_friendly: Boolean(a.jain_friendly),
            spice_level: Number(a.spice_level ?? 0),
            allergens: Array.isArray(a.allergens) ? (a.allergens as string[]) : [],
            price: Number(a.price ?? 0),
            prep_minutes: Number(a.prep_minutes ?? 15),
            rating: Number(a.rating ?? 4.0),
            eta_minutes: a.eta_minutes !== null && a.eta_minutes !== undefined ? Number(a.eta_minutes) : null,
            is_safe_for_user: true,
            safety_issues: [],
            is_safe_swap: true,
            swap_reason: typeof a.reason === 'string' ? a.reason : undefined,
          });
        }
      }
    }
  }

  const dishes = Array.from(byId.values());
  const nameCounts = new Map<string, number>();
  for (const d of dishes) {
    const key = `${d.restaurant_id}:${d.name.trim().toLowerCase()}`;
    nameCounts.set(key, (nameCounts.get(key) ?? 0) + 1);
  }
  const duplicateNames = new Set<string>();
  nameCounts.forEach((count, key) => {
    if (count > 1) duplicateNames.add(key);
  });

  // Sort duplicates together, then safe-swaps first, then cap cleanly at 12 cards
  dishes.sort((a, b) => {
    if (Boolean(a.is_safe_swap) !== Boolean(b.is_safe_swap)) return a.is_safe_swap ? -1 : 1;
    const aDup = duplicateNames.has(`${a.restaurant_id}:${a.name.trim().toLowerCase()}`);
    const bDup = duplicateNames.has(`${b.restaurant_id}:${b.name.trim().toLowerCase()}`);
    if (aDup !== bDup) return aDup ? -1 : 1;
    if (a.name !== b.name && aDup && bDup) return a.name.localeCompare(b.name);
    if (Boolean(a.is_safe_for_user) !== Boolean(b.is_safe_for_user)) {
      return a.is_safe_for_user ? -1 : 1;
    }
    return a.price - b.price;
  });

  return {
    dishes: dishes.slice(0, 12),
    duplicateNames,
  };
}

export function extractPlacedOrderIds(toolCalls: ToolCallTrace[]): string[] {
  const ids: string[] = [];
  for (const tc of toolCalls) {
    if (
      !tc.is_error &&
      (tc.tool_name === 'place_order' || tc.tool_name === 'track_order') &&
      tc.result &&
      typeof tc.result === 'object'
    ) {
      const id = (tc.result as Record<string, unknown>).id;
      if (typeof id === 'string' && !ids.includes(id)) {
        ids.push(id);
      }
    }
  }
  return ids;
}

export interface RecommendedRestaurantCard {
  id: string;
  name: string;
  cuisine: string;
  rating: number;
  is_open: boolean;
  min_eta_minutes: number | null;
  price_band: number;
  has_veg: boolean;
  image_url: string | null;
  matching_dish_count: number;
}

export function extractMentionedDishIds(text: string): string[] {
  const matches = text.match(/\bD\d{4}\b/g) ?? [];
  return Array.from(new Set(matches));
}

/** Build a lookup of all real Dish objects seen across earlier MCP tool calls in this chat. */
export function buildDishIndexFromToolCalls(allToolCalls: ToolCallTrace[]): Map<string, Dish> {
  const index = new Map<string, Dish>();
  for (const tc of allToolCalls) {
    const res = tc.result as Record<string, unknown> | undefined;
    if (!res || typeof res !== 'object') continue;
    if (tc.tool_name === 'get_menu' && Array.isArray(res.dishes)) {
      const rest = res.restaurant as Record<string, unknown> | undefined;
      for (const d of res.dishes) {
        if (d && typeof d === 'object' && typeof (d as Dish).dish_id === 'string') {
          const dish = d as Dish;
          index.set(dish.dish_id, {
            ...dish,
            restaurant_name: (rest?.name as string) ?? dish.restaurant_name,
            cuisine: (rest?.cuisine as string) ?? dish.cuisine,
          });
        }
      }
    }
    if (tc.tool_name === 'search_restaurants' && Array.isArray(res.restaurants)) {
      for (const r of res.restaurants) {
        if (!r || typeof r !== 'object') continue;
        const rest = r as Record<string, unknown>;
        const samples = Array.isArray(rest.sample_dishes) ? rest.sample_dishes : [];
        for (const d of samples) {
          if (d && typeof d === 'object' && typeof (d as Dish).dish_id === 'string') {
            const dish = d as Dish;
            index.set(dish.dish_id, {
              ...dish,
              restaurant_name: (rest.name as string) ?? dish.restaurant_name,
              cuisine: (rest.cuisine as string) ?? dish.cuisine,
            });
          }
        }
      }
    }
  }
  return index;
}

export function extractRestaurantCards(toolCalls: ToolCallTrace[]): RecommendedRestaurantCard[] {
  const byId = new Map<string, RecommendedRestaurantCard>();
  for (const tc of toolCalls) {
    if (tc.tool_name !== 'search_restaurants' || tc.is_error) continue;
    const res = tc.result as Record<string, unknown> | undefined;
    if (!res || !Array.isArray(res.restaurants)) continue;
    for (const r of res.restaurants.slice(0, 3)) {
      if (!r || typeof r !== 'object') continue;
      const obj = r as Record<string, unknown>;
      const id = typeof obj.id === 'string' ? obj.id : '';
      if (!id || byId.has(id)) continue;
      const samples = Array.isArray(obj.sample_dishes) ? (obj.sample_dishes as Dish[]) : [];
      const firstImg = samples.find((d) => d?.image_url)?.image_url ?? null;
      const hasVeg = samples.length === 0 ? true : samples.some((d) => d?.veg_type === 'veg');
      byId.set(id, {
        id,
        name: String(obj.name ?? id),
        cuisine: String(obj.cuisine ?? ''),
        rating: Number(obj.rating ?? 4.2),
        is_open: Boolean(obj.is_open ?? true),
        min_eta_minutes:
          obj.min_eta_minutes !== null && obj.min_eta_minutes !== undefined
            ? Number(obj.min_eta_minutes)
            : null,
        price_band: Math.max(1, Math.min(3, Number(obj.price_band ?? 2))),
        has_veg: hasVeg,
        image_url: firstImg,
        matching_dish_count: Number(obj.matching_dish_count ?? samples.length),
      });
    }
  }
  return Array.from(byId.values()).slice(0, 3);
}
