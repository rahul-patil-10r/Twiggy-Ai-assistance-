export type Diet = 'veg' | 'jain' | 'eggetarian' | 'nonveg';
export type VegType = 'veg' | 'egg' | 'nonveg';
export type OrderStatus =
  | 'PLACED'
  | 'ACCEPTED'
  | 'PREPARING'
  | 'OUT_FOR_DELIVERY'
  | 'DELIVERED'
  | 'CANCELLED';

export interface UserProfile {
  user_id: string;
  full_name: string | null;
  city: string;
  address_text: string;
  lat: number;
  lng: number;
  diet: Diet;
  allergens: string[];
  default_budget: number | null;
  updated_at?: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: 'bearer';
  user_id: string;
  email: string;
  profile: UserProfile;
}

export interface UntrustedMerchantText {
  trust_level: 'untrusted_merchant_data';
  text: string;
  warning: string;
  contains_suspicious_instructions: boolean;
  matched_patterns: string[];
}

export interface Dish {
  dish_id: string;
  restaurant_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
  image_url?: string | null;
  eta_minutes: number | null;
  is_safe_for_user: boolean | null;
  safety_issues: string[];
  restaurant_name?: string;
  cuisine?: string;
  is_safe_swap?: boolean;
  swap_reason?: string;
}

export interface RestaurantSummary {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  untrusted_description: UntrustedMerchantText;
  contains_suspicious_instructions: boolean;
  lat: number;
  lng: number;
  rating: number;
  open_hours: string;
  is_open: boolean;
  within_open_hours: boolean;
  is_late_night: boolean;
  price_band: number;
  distance_km: number | null;
  min_eta_minutes: number | null;
  matching_dish_count: number;
  sample_dishes: Dish[];
}

export interface RestaurantSearchResponse {
  count: number;
  city: string | null;
  user_lat: number | null;
  user_lng: number | null;
  enforce_open_hours: boolean;
  restaurants: RestaurantSummary[];
}

export interface MenuResponse {
  restaurant: RestaurantSummary;
  dish_count: number;
  dishes: Dish[];
}

export interface CartItem {
  dish_id: string;
  dish_name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  unit_price: number;
  prep_minutes: number;
  quantity: number;
  line_total: number;
  image_url?: string | null;
  is_safe_for_user: boolean | null;
  safety_issues: string[];
}

export interface Cart {
  cart_id: string | null;
  restaurant_id: string | null;
  restaurant_name: string | null;
  is_open: boolean | null;
  open_hours: string | null;
  within_open_hours: boolean | null;
  is_late_night: boolean | null;
  items: CartItem[];
  item_count: number;
  subtotal: number;
  eta_minutes: number | null;
  warnings: string[];
}

export interface MultiCart {
  restaurant_count: number;
  total_item_count: number;
  combined_subtotal: number;
  min_eta_minutes: number | null;
  max_eta_minutes: number | null;
  any_requires_reconfirmation: boolean;
  high_value_threshold_inr: number;
  carts: Cart[];
}

export interface OrderPreview {
  confirmation_id: string;
  restaurant_id: string;
  restaurant_name: string;
  items: CartItem[];
  total_amount: number;
  eta_minutes: number;
  requires_reconfirmation: boolean;
  high_value_threshold_inr: number;
  expires_at: string;
  delivery_address: string;
}

export interface SplitOrderPreview {
  order_count: number;
  combined_total: number;
  min_eta_minutes: number;
  max_eta_minutes: number;
  any_requires_reconfirmation: boolean;
  combined_requires_reconfirmation: boolean;
  high_value_threshold_inr: number;
  delivery_address: string;
  previews: OrderPreview[];
}

export interface OrderItem {
  dish_id: string;
  dish_name: string;
  veg_type: VegType;
  unit_price: number;
  quantity: number;
  line_total: number;
  image_url?: string | null;
}

export interface OrderTimelineStep {
  status: OrderStatus;
  reached: boolean;
  timestamp: string;
}

export interface Order {
  id: string;
  user_id: string;
  restaurant_id: string;
  restaurant_name: string;
  split_group_id?: string | null;
  confirmation_id: string;
  status: OrderStatus;
  total_amount: number;
  eta_minutes: number;
  delivery_address: string;
  delivery_lat: number;
  delivery_lng: number;
  created_at: string;
  status_updated_at: string;
  cancelled_at: string | null;
  can_cancel: boolean;
  items: OrderItem[];
  timeline: OrderTimelineStep[];
  eta_remaining_minutes?: number;
  next_step_in_seconds?: number;
  step_seconds?: number;
}

export interface SplitOrderPlaceResponse {
  split_group_id: string;
  order_count: number;
  combined_total: number;
  orders: Order[];
}

export interface OrderListResponse {
  count: number;
  orders: Order[];
}

export interface ToolCallTrace {
  tool_name: string;
  arguments: Record<string, unknown>;
  is_error: boolean;
  duration_ms?: number;
  error_code?: string | null;
  error_message?: string | null;
  guardrail_flags?: string[];
  result?: unknown;
}

export interface ChatSessionSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ChatMessage {
  id: string | number;
  role: 'user' | 'assistant';
  content: string;
  tool_calls: ToolCallTrace[];
  guardrail_flags?: string[];
  created_at: string;
  streaming?: boolean;
  statusText?: string;
  latency_ms?: number;
  model?: string;
  memory_used?: boolean;
  trackedOrderIds?: string[];
}

export interface ChatSessionDetail {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  messages: ChatMessage[];
}

export interface ChatMemory {
  past_order_count: number;
  favorite_restaurants: Array<{ restaurant_id: string; name: string; orders: number }>;
  favorite_dishes: Array<{
    dish_id: string;
    name: string;
    restaurant_name: string;
    quantity_ordered: number;
  }>;
  summary_text: string | null;
}

export interface ApiErrorPayload {
  detail?: string;
  code?: string;
  safe_alternatives?: Array<{
    dish_id: string;
    restaurant_id: string;
    restaurant_name: string;
    cuisine: string;
    name: string;
    price: number;
    eta_minutes: number | null;
    rating: number;
    reason: string;
  }>;
}

export interface GroupOrderItem {
  id: number;
  user_id: string;
  member_name: string;
  dish_id: string;
  dish_name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  unit_price: number;
  quantity: number;
  line_total: number;
  image_url?: string | null;
}

export interface GroupMemberSplit {
  user_id: string;
  member_name: string;
  item_count: number;
  subtotal: number;
}

export interface GroupOrder {
  id: string;
  code: string;
  title: string;
  share_path: string;
  host_user_id: string;
  is_host: boolean;
  restaurant_id: string;
  restaurant_name: string;
  is_open: boolean;
  status: 'OPEN' | 'ORDERED';
  order_id: string | null;
  item_count: number;
  combined_total: number;
  requires_reconfirmation: boolean;
  high_value_threshold_inr: number;
  items: GroupOrderItem[];
  member_splits: GroupMemberSplit[];
}

export type WeatherCondition = 'auto' | 'rainy' | 'hot' | 'cold' | 'pleasant';

export interface WeatherDishSuggestion {
  dish_id: string;
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
  image_url?: string | null;
  eta_minutes: number;
  weather_reason: string;
}

export interface WeatherSuggestionsResponse {
  city: string;
  condition: string;
  label: string;
  emoji: string;
  temp_c: number;
  headline: string;
  source: string;
  count: number;
  suggestions: WeatherDishSuggestion[];
}
