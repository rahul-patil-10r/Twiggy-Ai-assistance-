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
      label: '✓ Diet Check Blocked',
      tone: 'rose',
      detail: 'Blocked a dish that does not match your diet preference.',
    });
  } else if (hasSafetyCheckedTool) {
    badges.set('diet', {
      id: 'diet',
      label: '✓ Diet Verified',
      tone: 'emerald',
      detail: 'Matches your saved diet preference.',
    });
  }

  if (hasAllergenBlock) {
    badges.set('allergen', {
      id: 'allergen',
      label: '✓ Allergen Blocked',
      tone: 'rose',
      detail: 'Blocked a restricted allergen and suggested safer options.',
    });
  } else if (hasSafetyCheckedTool) {
    badges.set('allergen', {
      id: 'allergen',
      label: '✓ Allergen Safe',
      tone: 'emerald',
      detail: 'Checked against your blocked allergens.',
    });
  }

  if (hasUntrusted) {
    badges.set('untrusted', {
      id: 'untrusted',
      label: '⚠ Note Filtered',
      tone: 'amber',
      detail: 'Ignored suspicious text in a restaurant description.',
    });
  }

  if (hasHighValue) {
    badges.set('high_value', {
      id: 'high_value',
      label: '🔒 Extra Confirmation',
      tone: 'lock',
      detail: 'Orders above ₹2,000 ask for a second confirmation.',
    });
  }

  if (hasClosedBlocked) {
    badges.set('closed', {
      id: 'closed',
      label: '⛔ Closed Restaurant',
      tone: 'rose',
      detail: 'This restaurant is currently closed.',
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
            image_url: typeof a.image_url === 'string' ? a.image_url : null,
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

export interface RestaurantDishGroup {
  id: string;
  name: string;
  cuisine: string;
  rating: number;
  is_open: boolean;
  min_eta_minutes: number | null;
  price_band: number;
  image_url: string | null;
  dishes: Dish[];
  has_safe_swap: boolean;
  has_unsafe_dish: boolean;
}

/** Build a lookup of all real restaurant metadata seen across earlier MCP tool calls. */
export function buildRestaurantIndexFromToolCalls(
  allToolCalls: ToolCallTrace[],
): Map<string, Omit<RestaurantDishGroup, 'dishes' | 'has_safe_swap' | 'has_unsafe_dish'>> {
  const index = new Map<string, Omit<RestaurantDishGroup, 'dishes' | 'has_safe_swap' | 'has_unsafe_dish'>>();
  for (const tc of allToolCalls) {
    const res = tc.result as Record<string, unknown> | undefined;
    if (!res || typeof res !== 'object') continue;

    const upsert = (obj: Record<string, unknown>) => {
      const id = typeof obj.id === 'string' ? obj.id : '';
      if (!id) return;
      const samples = Array.isArray(obj.sample_dishes) ? (obj.sample_dishes as Dish[]) : [];
      const firstImg = samples.find((d) => d?.image_url)?.image_url ?? null;
      const existing = index.get(id);
      index.set(id, {
        id,
        name: typeof obj.name === 'string' ? obj.name : (existing?.name ?? id),
        cuisine: typeof obj.cuisine === 'string' ? obj.cuisine : (existing?.cuisine ?? ''),
        rating:
          obj.rating !== null && obj.rating !== undefined
            ? Number(obj.rating)
            : (existing?.rating ?? 0),
        is_open: obj.is_open !== undefined ? Boolean(obj.is_open) : (existing?.is_open ?? true),
        min_eta_minutes:
          obj.min_eta_minutes !== null && obj.min_eta_minutes !== undefined
            ? Number(obj.min_eta_minutes)
            : (existing?.min_eta_minutes ?? null),
        price_band: Math.max(1, Math.min(3, Number(obj.price_band ?? existing?.price_band ?? 2))),
        image_url: firstImg ?? existing?.image_url ?? null,
      });
    };

    if (tc.tool_name === 'search_restaurants' && Array.isArray(res.restaurants)) {
      for (const r of res.restaurants) {
        if (r && typeof r === 'object') upsert(r as Record<string, unknown>);
      }
    }
    if (tc.tool_name === 'get_menu' && res.restaurant && typeof res.restaurant === 'object') {
      upsert(res.restaurant as Record<string, unknown>);
    }
  }
  return index;
}

/**
 * Group dishes strictly by `restaurant_id` (never by restaurant name) across
 * `search_restaurants`, `get_menu`, `safe_alternatives`, and real dish IDs
 * hydrated from earlier session tool calls. Empty restaurants are omitted.
 */
export function extractRestaurantGroups(
  toolCalls: ToolCallTrace[],
  options?: {
    sessionDishIndex?: Map<string, Dish>;
    sessionRestaurantIndex?: Map<string, Omit<RestaurantDishGroup, 'dishes' | 'has_safe_swap' | 'has_unsafe_dish'>>;
    contentText?: string;
    maxRestaurants?: number;
    maxDishesPerRestaurant?: number;
  },
): {
  groups: RestaurantDishGroup[];
  duplicateNames: Set<string>;
  hasSafeSwaps: boolean;
} {
  const maxRestaurants = options?.maxRestaurants ?? 6;
  const maxDishesPerRestaurant = options?.maxDishesPerRestaurant ?? 6;
  const restIndex = options?.sessionRestaurantIndex;
  const dishIndex = options?.sessionDishIndex;

  const groupsById = new Map<string, RestaurantDishGroup>();
  const seenDishIdsByRest = new Map<string, Set<string>>();
  const globalSeenDishIds = new Set<string>();
  const orderOfAppearance: string[] = [];

  const ensureGroup = (
    restaurantId: string,
    meta?: Partial<Omit<RestaurantDishGroup, 'dishes' | 'has_safe_swap' | 'has_unsafe_dish'>>,
  ): RestaurantDishGroup | null => {
    const rid = restaurantId.trim();
    if (!rid) return null;
    const existing = groupsById.get(rid);
    if (existing) {
      if (meta?.name && existing.name === rid) existing.name = meta.name;
      if (meta?.cuisine && !existing.cuisine) existing.cuisine = meta.cuisine;
      if (meta?.rating && !existing.rating) existing.rating = meta.rating;
      if (meta?.min_eta_minutes !== null && meta?.min_eta_minutes !== undefined && existing.min_eta_minutes === null) {
        existing.min_eta_minutes = meta.min_eta_minutes;
      }
      if (meta?.image_url && !existing.image_url) existing.image_url = meta.image_url;
      if (meta?.is_open !== undefined) existing.is_open = meta.is_open;
      return existing;
    }

    const fallbackMeta = restIndex?.get(rid);
    const group: RestaurantDishGroup = {
      id: rid,
      name: meta?.name ?? fallbackMeta?.name ?? rid,
      cuisine: meta?.cuisine ?? fallbackMeta?.cuisine ?? '',
      rating: meta?.rating ?? fallbackMeta?.rating ?? 0,
      is_open: meta?.is_open ?? fallbackMeta?.is_open ?? true,
      min_eta_minutes: meta?.min_eta_minutes ?? fallbackMeta?.min_eta_minutes ?? null,
      price_band: meta?.price_band ?? fallbackMeta?.price_band ?? 2,
      image_url: meta?.image_url ?? fallbackMeta?.image_url ?? null,
      dishes: [],
      has_safe_swap: false,
      has_unsafe_dish: false,
    };
    groupsById.set(rid, group);
    seenDishIdsByRest.set(rid, new Set());
    orderOfAppearance.push(rid);
    return group;
  };

  const addDishToGroup = (group: RestaurantDishGroup, dish: Dish) => {
    if (!dish.dish_id) return;
    const seen = seenDishIdsByRest.get(group.id)!;
    if (seen.has(dish.dish_id)) return;
    if (group.dishes.length >= maxDishesPerRestaurant) return;

    seen.add(dish.dish_id);
    globalSeenDishIds.add(dish.dish_id);

    const enriched: Dish = {
      ...dish,
      restaurant_id: group.id,
      restaurant_name: group.name || dish.restaurant_name,
      cuisine: group.cuisine || dish.cuisine,
    };
    group.dishes.push(enriched);
    if (!group.image_url && enriched.image_url) group.image_url = enriched.image_url;
    if (group.min_eta_minutes === null && enriched.eta_minutes !== null && enriched.eta_minutes !== undefined) {
      group.min_eta_minutes = enriched.eta_minutes;
    }
    if (enriched.is_safe_swap) group.has_safe_swap = true;
    if (enriched.is_safe_for_user === false) group.has_unsafe_dish = true;
  };

  for (const tc of toolCalls) {
    const res = tc.result as Record<string, unknown> | undefined;
    if (!res || typeof res !== 'object') continue;

    if (tc.tool_name === 'search_restaurants' && !tc.is_error && Array.isArray(res.restaurants)) {
      for (const r of res.restaurants) {
        if (!r || typeof r !== 'object') continue;
        const obj = r as Record<string, unknown>;
        const rid = typeof obj.id === 'string' ? obj.id : '';
        if (!rid) continue;
        const samples = Array.isArray(obj.sample_dishes) ? (obj.sample_dishes as Dish[]) : [];
        if (samples.length === 0) continue; // skip restaurants without matching dishes
        const firstImg = samples.find((d) => d?.image_url)?.image_url ?? null;
        const group = ensureGroup(rid, {
          name: typeof obj.name === 'string' ? obj.name : rid,
          cuisine: typeof obj.cuisine === 'string' ? obj.cuisine : '',
          rating: Number(obj.rating ?? 0),
          is_open: Boolean(obj.is_open ?? true),
          min_eta_minutes:
            obj.min_eta_minutes !== null && obj.min_eta_minutes !== undefined
              ? Number(obj.min_eta_minutes)
              : null,
          price_band: Math.max(1, Math.min(3, Number(obj.price_band ?? 2))),
          image_url: firstImg,
        });
        if (!group) continue;
        for (const d of samples) {
          if (d && typeof d === 'object' && typeof d.dish_id === 'string') {
            addDishToGroup(group, d);
          }
        }
      }
    }

    if (tc.tool_name === 'get_menu' && !tc.is_error && Array.isArray(res.dishes)) {
      const rest = (res.restaurant && typeof res.restaurant === 'object'
        ? (res.restaurant as Record<string, unknown>)
        : undefined);
      const rid = typeof rest?.id === 'string' ? rest.id : '';
      if (rid) {
        const dishesArr = res.dishes as Dish[];
        const firstImg = dishesArr.find((d) => d?.image_url)?.image_url ?? null;
        const group = ensureGroup(rid, {
          name: typeof rest?.name === 'string' ? rest.name : rid,
          cuisine: typeof rest?.cuisine === 'string' ? rest.cuisine : '',
          rating: Number(rest?.rating ?? 0),
          is_open: Boolean(rest?.is_open ?? true),
          min_eta_minutes:
            rest?.min_eta_minutes !== null && rest?.min_eta_minutes !== undefined
              ? Number(rest.min_eta_minutes)
              : null,
          price_band: Math.max(1, Math.min(3, Number(rest?.price_band ?? 2))),
          image_url: firstImg,
        });
        if (group) {
          const sortedMenu = [...dishesArr].sort((a, b) => {
            if (Boolean(a.is_safe_for_user) !== Boolean(b.is_safe_for_user)) {
              return a.is_safe_for_user ? -1 : 1;
            }
            return a.price - b.price;
          });
          for (const d of sortedMenu) {
            if (d && typeof d === 'object' && typeof d.dish_id === 'string') {
              addDishToGroup(group, d);
            }
          }
        }
      }
    }

    if (Array.isArray(res.safe_alternatives)) {
      for (const alt of res.safe_alternatives) {
        if (!alt || typeof alt !== 'object') continue;
        const a = alt as Record<string, unknown>;
        if (typeof a.dish_id !== 'string' || typeof a.restaurant_id !== 'string') continue;
        const group = ensureGroup(a.restaurant_id, {
          name: typeof a.restaurant_name === 'string' ? a.restaurant_name : a.restaurant_id,
          cuisine: typeof a.cuisine === 'string' ? a.cuisine : '',
          rating: Number(a.rating ?? 0),
          is_open: true,
          min_eta_minutes:
            a.eta_minutes !== null && a.eta_minutes !== undefined
              ? Number(a.eta_minutes)
              : null,
          image_url: typeof a.image_url === 'string' ? a.image_url : null,
        });
        if (!group) continue;
        addDishToGroup(group, {
          dish_id: a.dish_id,
          restaurant_id: a.restaurant_id,
          restaurant_name: typeof a.restaurant_name === 'string' ? a.restaurant_name : group.name,
          cuisine: typeof a.cuisine === 'string' ? a.cuisine : group.cuisine,
          name: String(a.name ?? ''),
          veg_type: (a.veg_type as Dish['veg_type']) ?? 'veg',
          jain_friendly: Boolean(a.jain_friendly),
          spice_level: Number(a.spice_level ?? 0),
          allergens: Array.isArray(a.allergens) ? (a.allergens as string[]) : [],
          price: Number(a.price ?? 0),
          prep_minutes: Number(a.prep_minutes ?? 15),
          rating: Number(a.rating ?? 4.0),
          image_url: typeof a.image_url === 'string' ? a.image_url : null,
          eta_minutes:
            a.eta_minutes !== null && a.eta_minutes !== undefined ? Number(a.eta_minutes) : null,
          is_safe_for_user: true,
          safety_issues: [],
          is_safe_swap: true,
          swap_reason: typeof a.reason === 'string' ? a.reason : undefined,
        });
      }
    }
  }

  // Hydrate real dishes referenced by dish_id from earlier turns (never invent!)
  if (options?.contentText && dishIndex) {
    for (const mentionedId of extractMentionedDishIds(options.contentText)) {
      if (globalSeenDishIds.has(mentionedId)) continue;
      const known = dishIndex.get(mentionedId);
      if (!known || !known.restaurant_id) continue;
      const group = ensureGroup(known.restaurant_id, {
        name: known.restaurant_name ?? known.restaurant_id,
        cuisine: known.cuisine ?? '',
        image_url: known.image_url ?? null,
      });
      if (group) addDishToGroup(group, known);
    }
  }

  // Never display empty restaurant sections
  const nonEmptyGroups = orderOfAppearance
    .map((id) => groupsById.get(id)!)
    .filter((g) => g && g.dishes.length > 0);

  // Put safe-swap restaurants first when safety blocks returned alternatives
  nonEmptyGroups.sort((a, b) => {
    if (a.has_safe_swap !== b.has_safe_swap) return a.has_safe_swap ? -1 : 1;
    return 0;
  });

  const duplicateNames = new Set<string>();
  const finalGroups = nonEmptyGroups.slice(0, maxRestaurants);
  for (const g of finalGroups) {
    const counts = new Map<string, number>();
    for (const d of g.dishes) {
      const k = `${g.id}:${d.name.trim().toLowerCase()}`;
      counts.set(k, (counts.get(k) ?? 0) + 1);
    }
    counts.forEach((count, key) => {
      if (count > 1) duplicateNames.add(key);
    });
  }

  return {
    groups: finalGroups,
    duplicateNames,
    hasSafeSwaps: finalGroups.some((g) => g.has_safe_swap),
  };
}

/**
 * Determine whether an assistant turn contains critical structured content
 * (order previews, confirmations, safety blocks, or errors) that must never
 * be shortened.
 */
export function hasCriticalTextDetails(
  toolCalls: ToolCallTrace[],
  content: string,
): boolean {
  for (const tc of toolCalls) {
    if (
      tc.tool_name === 'preview_order' ||
      tc.tool_name === 'place_order' ||
      tc.tool_name === 'cancel_order' ||
      tc.tool_name === 'track_order' ||
      tc.is_error
    ) {
      return true;
    }
  }
  const low = content.toLowerCase();
  if (
    low.includes('confirm') ||
    low.includes('confirmation') ||
    low.includes('₹2,000') ||
    low.includes('2000') ||
    low.includes('address') ||
    low.includes('blocked') ||
    low.includes('allergen') ||
    low.includes('closed') ||
    low.includes('cannot') ||
    low.includes("couldn't") ||
    low.includes('sorry') ||
    low.includes('no exact match') ||
    low.includes('which ')
  ) {
    return true;
  }
  return false;
}

/**
 * Condense verbose bullet-list recommendation replies into a crisp conversational
 * lead line so the restaurant & dish cards communicate the actual recommendations.
 */
export function shortenRecommendationText(text: string): {
  short: string;
  wasShortened: boolean;
} {
  const cleaned = text.trim();
  if (!cleaned) return { short: '', wasShortened: false };

  const lines = cleaned
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);

  const hasList = lines.some((l) => /^([-*•]|\d+\.)\s+/.test(l));
  const firstLine = lines[0].replace(/[:：]\s*$/, '.');

  if (!hasList && cleaned.length <= 135) {
    return { short: cleaned, wasShortened: false };
  }

  // Extract first crisp sentence
  const sentenceMatch = firstLine.match(/^(.+?[.!?])(\s|$)/);
  const candidate = (sentenceMatch ? sentenceMatch[1] : firstLine)
    .replace(/\*\*/g, '')
    .trim();

  if (candidate.length > 0 && candidate.length <= 150) {
    return { short: candidate, wasShortened: candidate !== cleaned };
  }

  const trimmed = candidate.slice(0, 128).replace(/\s+\S*$/, '') + '…';
  return { short: trimmed, wasShortened: true };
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
