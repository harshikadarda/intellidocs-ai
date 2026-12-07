import {
  createContext,
  useCallback,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { setUnauthorizedHandler } from "../services/api";
import {
  fetchCurrentUser,
  loginUser,
  registerUser,
} from "../services/authService";
import type { LoginPayload, RegisterPayload, UserProfile } from "../types/auth";

const TOKEN_STORAGE_KEY = "intellidocs_access_token";

export interface AuthContextValue {
  user: UserProfile | null;
  token: string | null;
  initializing: boolean;
  login: (payload: LoginPayload) => Promise<void>;
  register: (payload: RegisterPayload) => Promise<void>;
  logout: () => void;
}

export const AuthContext = createContext<AuthContextValue | undefined>(undefined);

/**
 * Stores the JWT bearer token in localStorage for SPA compatibility with the
 * existing FastAPI Bearer auth endpoints. Note: localStorage is accessible to
 * same-origin scripts; HttpOnly cookies would be required for XSS-isolated storage.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() =>
    localStorage.getItem(TOKEN_STORAGE_KEY)
  );
  const [user, setUser] = useState<UserProfile | null>(null);
  const [initializing, setInitializing] = useState<boolean>(true);

  useEffect(() => {
    let cancelled = false;

    async function hydrateUser() {
      if (!token) {
        if (!cancelled) {
          setUser(null);
          setInitializing(false);
        }
        return;
      }

      if (user) {
        if (!cancelled) {
          setInitializing(false);
        }
        return;
      }

      try {
        const profile = await fetchCurrentUser(token);
        if (!cancelled) {
          setUser(profile);
        }
      } catch {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
        if (!cancelled) {
          setToken(null);
          setUser(null);
        }
      } finally {
        if (!cancelled) {
          setInitializing(false);
        }
      }
    }

    void hydrateUser();
    return () => {
      cancelled = true;
    };
    // Hydrate profile only when token changes (login sets user directly)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  const login = useCallback(async (payload: LoginPayload) => {
    const res = await loginUser(payload);
    localStorage.setItem(TOKEN_STORAGE_KEY, res.access_token);
    setToken(res.access_token);
    setUser(res.user);
  }, []);

  const register = useCallback(
    async (payload: RegisterPayload) => {
      await registerUser(payload);
      await login({ email: payload.email, password: payload.password });
    },
    [login]
  );

  const logout = useCallback(() => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(logout);
    return () => {
      setUnauthorizedHandler(null);
    };
  }, [logout]);

  return (
    <AuthContext.Provider
      value={{ user, token, initializing, login, register, logout }}
    >
      {children}
    </AuthContext.Provider>
  );
}
