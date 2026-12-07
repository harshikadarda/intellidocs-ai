import { apiRequest } from "./api";
import type {
  LoginPayload,
  RegisterPayload,
  TokenResponse,
  UserProfile,
} from "../types/auth";

export async function registerUser(payload: RegisterPayload): Promise<UserProfile> {
  return apiRequest<UserProfile>("/api/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function loginUser(payload: LoginPayload): Promise<TokenResponse> {
  return apiRequest<TokenResponse>("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function fetchCurrentUser(token: string): Promise<UserProfile> {
  return apiRequest<UserProfile>("/api/auth/me", {
    method: "GET",
    token,
  });
}
