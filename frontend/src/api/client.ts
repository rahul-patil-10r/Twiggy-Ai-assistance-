import type {
  ApiErrorPayload,
  AuthResponse,
  Cart,
  ChatMemory,
  ChatSessionDetail,
  ChatSessionSummary,
  Diet,
  GroupOrder,
  MenuResponse,
  MultiCart,
  Order,
  OrderListResponse,
  OrderPreview,
  RestaurantSearchResponse,
  SplitOrderPlaceResponse,
  SplitOrderPreview,
  UserProfile,
  WeatherCondition,
  WeatherSuggestionsResponse,
} from '../types';

export class ApiError extends Error {
  status: number;
  code?: string;
  payload?: ApiErrorPayload;

  constructor(message: string, status: number, payload?: ApiErrorPayload) {
    super(message);
    this.status = status;
    this.code = payload?.code;
    this.payload = payload;
  }
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL || import.meta.env.API_BASE_URL || '').replace(
  /\/$/,
  '',
);

async function request<T>(
  path: string,
  options: RequestInit & { token?: string | null } = {},
): Promise<T> {
  const { token, headers, ...rest } = options;
  const reqHeaders = new Headers(headers);
  if (rest.body && !reqHeaders.has('Content-Type')) {
    reqHeaders.set('Content-Type', 'application/json');
  }
  if (token) {
    reqHeaders.set('Authorization', `Bearer ${token}`);
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...rest,
    headers: reqHeaders,
  });

  if (res.status === 204) {
    return undefined as T;
  }

  const contentType = res.headers.get('content-type') ?? '';
  const data = contentType.includes('application/json') ? await res.json() : await res.text();

  if (!res.ok) {
    const payload: ApiErrorPayload =
      typeof data === 'object' && data !== null ? (data as ApiErrorPayload) : { detail: String(data) };
    const msg =
      payload.detail ??
      (Array.isArray((data as { detail?: unknown }).detail)
        ? 'Please check your input fields.'
        : `Request failed (${res.status})`);
    throw new ApiError(msg, res.status, payload);
  }
  return data as T;
}

// ---------------------------------------------------------------------------
// Auth & Profile
// ---------------------------------------------------------------------------

export function signup(body: {
  email: string;
  password: string;
  full_name?: string;
  city: string;
  address_text: string;
  lat: number;
  lng: number;
  diet: Diet;
  allergens: string[];
  default_budget?: number | null;
}): Promise<AuthResponse> {
  return request<AuthResponse>('/api/auth/signup', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function login(email: string, password: string): Promise<AuthResponse> {
  return request<AuthResponse>('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  });
}

export function getProfile(token: string): Promise<UserProfile> {
  return request<UserProfile>('/api/profile', { token });
}

export function updateProfile(
  token: string,
  patch: Partial<{
    full_name: string | null;
    city: string;
    address_text: string;
    lat: number;
    lng: number;
    diet: Diet;
    allergens: string[];
    default_budget: number | null;
  }>,
): Promise<UserProfile> {
  return request<UserProfile>('/api/profile', {
    method: 'PATCH',
    token,
    body: JSON.stringify(patch),
  });
}

// ---------------------------------------------------------------------------
// Restaurants & Menus (incl. Late-Night Mode & IST Demo Clock)
// ---------------------------------------------------------------------------

export function searchRestaurants(
  token: string | null,
  params: {
    city?: string;
    cuisine?: string;
    late_night?: boolean;
    is_open?: boolean;
    at_time?: string;
    q?: string;
    limit?: number;
  } = {},
): Promise<RestaurantSearchResponse> {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') {
      qs.set(k, String(v));
    }
  });
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return request<RestaurantSearchResponse>(`/api/restaurants${suffix}`, { token });
}

export function getRestaurantMenu(
  token: string | null,
  restaurantId: string,
  params: { at_time?: string; only_safe?: boolean } = {},
): Promise<MenuResponse> {
  const qs = new URLSearchParams();
  if (params.at_time) qs.set('at_time', params.at_time);
  if (params.only_safe) qs.set('only_safe', 'true');
  const suffix = qs.toString() ? `?${qs.toString()}` : '';
  return request<MenuResponse>(`/api/restaurants/${restaurantId}/menu${suffix}`, { token });
}

// ---------------------------------------------------------------------------
// Cart & Orders
// ---------------------------------------------------------------------------

export function getCart(token: string, restaurantId?: string): Promise<Cart> {
  const qs = restaurantId ? `?restaurant_id=${encodeURIComponent(restaurantId)}` : '';
  return request<Cart>(`/api/cart${qs}`, { token });
}

export function getAllCarts(token: string): Promise<MultiCart> {
  return request<MultiCart>('/api/cart/all', { token });
}

export function addCartItem(
  token: string,
  dishId: string,
  quantity = 1,
  mode: 'add' | 'set' = 'add',
  allowMultiRestaurant = false,
): Promise<Cart> {
  return request<Cart>('/api/cart/items', {
    method: 'POST',
    token,
    body: JSON.stringify({
      dish_id: dishId,
      quantity,
      mode,
      allow_multi_restaurant: allowMultiRestaurant,
    }),
  });
}

export function updateCartItemQty(token: string, dishId: string, quantity: number): Promise<Cart> {
  return request<Cart>(`/api/cart/items/${dishId}`, {
    method: 'PATCH',
    token,
    body: JSON.stringify({ quantity }),
  });
}

export function removeCartItem(token: string, dishId: string): Promise<Cart> {
  return request<Cart>(`/api/cart/items/${dishId}`, {
    method: 'DELETE',
    token,
  });
}

export function clearRestaurantCart(token: string, restaurantId: string): Promise<Cart> {
  return request<Cart>(`/api/cart/${encodeURIComponent(restaurantId)}`, {
    method: 'DELETE',
    token,
  });
}

export function clearCart(token: string): Promise<Cart> {
  return request<Cart>('/api/cart', {
    method: 'DELETE',
    token,
  });
}

export function previewOrder(token: string, restaurantId?: string): Promise<OrderPreview> {
  const qs = restaurantId ? `?restaurant_id=${encodeURIComponent(restaurantId)}` : '';
  return request<OrderPreview>(`/api/orders/preview${qs}`, {
    method: 'POST',
    token,
  });
}

export function previewSplitOrders(
  token: string,
  restaurantIds?: string[],
): Promise<SplitOrderPreview> {
  return request<SplitOrderPreview>('/api/orders/split/preview', {
    method: 'POST',
    token,
    body: restaurantIds ? JSON.stringify({ restaurant_ids: restaurantIds }) : undefined,
  });
}

export function placeOrder(
  token: string,
  confirmationId: string,
  highValueConfirmed = false,
): Promise<Order> {
  return request<Order>('/api/orders', {
    method: 'POST',
    token,
    body: JSON.stringify({
      confirmation_id: confirmationId,
      high_value_confirmed: highValueConfirmed,
    }),
  });
}

export function placeSplitOrders(
  token: string,
  confirmations: Array<{ confirmation_id: string; high_value_confirmed: boolean }>,
): Promise<SplitOrderPlaceResponse> {
  return request<SplitOrderPlaceResponse>('/api/orders/split', {
    method: 'POST',
    token,
    body: JSON.stringify({ confirmations }),
  });
}

export function listOrders(token: string): Promise<OrderListResponse> {
  return request<OrderListResponse>('/api/orders', { token });
}

export function cancelOrder(token: string, orderId: string): Promise<Order> {
  return request<Order>(`/api/orders/${orderId}/cancel`, {
    method: 'POST',
    token,
  });
}

// ---------------------------------------------------------------------------
// Shared Group Cart Links (Bonus) & Weather Suggestions (Bonus)
// ---------------------------------------------------------------------------

export function listMyGroups(token: string): Promise<GroupOrder[]> {
  return request<GroupOrder[]>('/api/groups', { token });
}

export function createGroupOrder(
  token: string,
  restaurantId: string,
  title = 'Team Group Order',
): Promise<GroupOrder> {
  return request<GroupOrder>('/api/groups', {
    method: 'POST',
    token,
    body: JSON.stringify({ restaurant_id: restaurantId, title }),
  });
}

export function getGroupOrder(token: string, code: string): Promise<GroupOrder> {
  return request<GroupOrder>(`/api/groups/${encodeURIComponent(code)}`, { token });
}

export function addGroupItem(
  token: string,
  code: string,
  dishId: string,
  quantity = 1,
): Promise<GroupOrder> {
  return request<GroupOrder>(`/api/groups/${encodeURIComponent(code)}/items`, {
    method: 'POST',
    token,
    body: JSON.stringify({ dish_id: dishId, quantity }),
  });
}

export function removeGroupItem(
  token: string,
  code: string,
  itemId: number,
): Promise<GroupOrder> {
  return request<GroupOrder>(`/api/groups/${encodeURIComponent(code)}/items/${itemId}`, {
    method: 'DELETE',
    token,
  });
}

export function checkoutGroupOrder(
  token: string,
  code: string,
  highValueConfirmed = false,
): Promise<GroupOrder> {
  return request<GroupOrder>(`/api/groups/${encodeURIComponent(code)}/checkout`, {
    method: 'POST',
    token,
    body: JSON.stringify({ high_value_confirmed: highValueConfirmed }),
  });
}

export function getWeatherSuggestions(
  token: string,
  condition: WeatherCondition = 'auto',
  city?: string,
  limit = 6,
): Promise<WeatherSuggestionsResponse> {
  const qs = new URLSearchParams({ condition, limit: String(limit) });
  if (city) qs.set('city', city);
  return request<WeatherSuggestionsResponse>(`/api/suggestions/weather?${qs.toString()}`, {
    token,
  });
}

// ---------------------------------------------------------------------------
// Local Open-Source Voice Stack (faster-whisper STT + kokoro-onnx TTS)
// ---------------------------------------------------------------------------

export interface VoiceStatus {
  stt_engine: string;
  stt_model: string;
  stt_ready: boolean;
  tts_engine: string;
  tts_model: string;
  tts_ready: boolean;
  default_voice_en: string;
  default_voice_hi: string;
  available_voices: string[];
}

export interface SttResult {
  text: string;
  language: string;
  duration_ms: number;
  engine: string;
}

export function getVoiceStatus(): Promise<VoiceStatus> {
  return request<VoiceStatus>('/api/voice/status');
}

export async function transcribeAudio(
  token: string,
  audioBlob: Blob,
  language: 'auto' | 'en' | 'hi' = 'auto',
): Promise<SttResult> {
  const form = new FormData();
  const ext = audioBlob.type.includes('ogg')
    ? 'ogg'
    : audioBlob.type.includes('mp4')
      ? 'm4a'
      : audioBlob.type.includes('wav')
        ? 'wav'
        : 'webm';
  form.append('file', audioBlob, `utterance.${ext}`);
  form.append('language', language);

  const res = await fetch(`${API_BASE}/api/voice/stt`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
    body: form,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new ApiError(text || `STT failed (${res.status})`, res.status);
  }
  return (await res.json()) as SttResult;
}

export async function synthesizeSpeech(
  token: string,
  text: string,
  lang: 'en-IN' | 'hi-IN' = 'en-IN',
  signal?: AbortSignal,
): Promise<Blob> {
  const res = await fetch(`${API_BASE}/api/voice/tts`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ text, lang }),
    signal,
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new ApiError(detail || `TTS failed (${res.status})`, res.status);
  }
  return await res.blob();
}

// ---------------------------------------------------------------------------
// Chat Sessions & G2 Memory
// ---------------------------------------------------------------------------

export function listChatSessions(token: string): Promise<ChatSessionSummary[]> {
  return request<ChatSessionSummary[]>('/api/chat/sessions', { token });
}

export function createChatSession(token: string, title = 'New Order Chat'): Promise<ChatSessionSummary> {
  return request<ChatSessionSummary>('/api/chat/sessions', {
    method: 'POST',
    token,
    body: JSON.stringify({ title }),
  });
}

export function getChatSession(token: string, sessionId: string): Promise<ChatSessionDetail> {
  return request<ChatSessionDetail>(`/api/chat/sessions/${sessionId}`, { token });
}

export function deleteChatSession(token: string, sessionId: string): Promise<void> {
  return request<void>(`/api/chat/sessions/${sessionId}`, {
    method: 'DELETE',
    token,
  });
}

export function getChatMemory(token: string): Promise<ChatMemory> {
  return request<ChatMemory>('/api/chat/memory', { token });
}

// ---------------------------------------------------------------------------
// SSE Stream Helpers (Authenticated via Bearer Header using fetch ReadableStream)
// ---------------------------------------------------------------------------

async function consumeSse(
  response: Response,
  onEvent: (event: string, data: Record<string, unknown>) => void,
): Promise<void> {
  if (!response.body) {
    throw new Error('Streaming response body unavailable.');
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIdx = buffer.indexOf('\n\n');
    while (sepIdx !== -1) {
      const rawBlock = buffer.slice(0, sepIdx);
      buffer = buffer.slice(sepIdx + 2);

      let eventName = 'message';
      const dataLines: string[] = [];
      for (const line of rawBlock.split('\n')) {
        if (line.startsWith('event:')) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith('data:')) {
          dataLines.push(line.slice(5).trim());
        }
      }
      if (dataLines.length > 0) {
        try {
          const parsed = JSON.parse(dataLines.join('\n')) as Record<string, unknown>;
          onEvent(eventName, parsed);
        } catch {
          // ignore malformed SSE fragment
        }
      }
      sepIdx = buffer.indexOf('\n\n');
    }
  }
}

export async function streamChatTurn(
  token: string,
  payload: { message: string; session_id?: string | null },
  onEvent: (event: string, data: Record<string, unknown>) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/chat/stream`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(payload),
    signal,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new ApiError(text || `Chat stream failed (${res.status})`, res.status);
  }
  await consumeSse(res, onEvent);
}

export async function streamOrderStatus(
  token: string,
  orderId: string,
  onUpdate: (order: Order, isDone: boolean) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/orders/${orderId}/stream`, {
    method: 'GET',
    headers: {
      Authorization: `Bearer ${token}`,
    },
    signal,
  });
  if (!res.ok) {
    throw new ApiError(`Order stream failed (${res.status})`, res.status);
  }
  await consumeSse(res, (eventName, data) => {
    if (eventName === 'order_update' || eventName === 'done') {
      onUpdate(data as unknown as Order, eventName === 'done');
    }
  });
}
