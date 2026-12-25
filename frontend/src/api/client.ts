import type {
  ApiErrorPayload,
  AuthResponse,
  Cart,
  ChatMemory,
  ChatSessionDetail,
  ChatSessionSummary,
  Diet,
  MenuResponse,
  Order,
  OrderListResponse,
  OrderPreview,
  RestaurantSearchResponse,
  UserProfile,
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

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');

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

export function getCart(token: string): Promise<Cart> {
  return request<Cart>('/api/cart', { token });
}

export function addCartItem(
  token: string,
  dishId: string,
  quantity = 1,
  mode: 'add' | 'set' = 'add',
): Promise<Cart> {
  return request<Cart>('/api/cart/items', {
    method: 'POST',
    token,
    body: JSON.stringify({ dish_id: dishId, quantity, mode }),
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

export function clearCart(token: string): Promise<Cart> {
  return request<Cart>('/api/cart', {
    method: 'DELETE',
    token,
  });
}

export function previewOrder(token: string): Promise<OrderPreview> {
  return request<OrderPreview>('/api/orders/preview', {
    method: 'POST',
    token,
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
