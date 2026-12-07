"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  createUserWithEmailAndPassword,
  onAuthStateChanged,
  signInWithEmailAndPassword,
  signInWithPopup,
  signOut as fbSignOut,
  updateProfile,
  type User,
} from "firebase/auth";
import { fetchMe } from "@/lib/api";
import { getFirebaseAuth, googleProvider } from "@/lib/firebase";
import type { SermonJob, UserProfile } from "@/lib/types";

interface AuthContextValue {
  firebaseUser: User | null;
  profile: UserProfile | null;
  jobs: SermonJob[];
  idToken: string | null;
  getFreshIdToken: () => Promise<string | null>;
  loading: boolean;
  refreshAccount: () => Promise<void>;
  signInEmail: (email: string, password: string) => Promise<void>;
  signUpEmail: (email: string, password: string, displayName: string) => Promise<void>;
  signInGoogle: () => Promise<void>;
  signOut: () => Promise<void>;
  setJobs: React.Dispatch<React.SetStateAction<SermonJob[]>>;
}

const AuthContext = createContext<AuthContextValue>({
  firebaseUser: null,
  profile: null,
  jobs: [],
  idToken: null,
  getFreshIdToken: async () => null,
  loading: true,
  refreshAccount: async () => {},
  signInEmail: async () => {},
  signUpEmail: async () => {},
  signInGoogle: async () => {},
  signOut: async () => {},
  setJobs: () => {},
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [firebaseUser, setFirebaseUser] = useState<User | null>(null);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [jobs, setJobs] = useState<SermonJob[]>([]);
  const [idToken, setIdToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const loadAccount = useCallback(async (user: User | null) => {
    if (!user) {
      setProfile(null);
      setJobs([]);
      setIdToken(null);
      setLoading(false);
      return;
    }
    try {
      const token = await user.getIdToken();
      setIdToken(token);
      const data = await fetchMe(token);
      setProfile(data.user);
      setJobs(data.jobs);
    } catch (err) {
      console.error("Failed loading account:", err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const auth = getFirebaseAuth();
    if (!auth) {
      setLoading(false);
      return;
    }
    const unsub = onAuthStateChanged(auth, (user) => {
      setFirebaseUser(user);
      void loadAccount(user);
    });
    return () => unsub();
  }, [loadAccount]);

  const refreshAccount = useCallback(async () => {
    if (firebaseUser) {
      await loadAccount(firebaseUser);
    }
  }, [firebaseUser, loadAccount]);

  const getFreshIdToken = useCallback(async (): Promise<string | null> => {
    if (!firebaseUser) return idToken;
    try {
      const fresh = await firebaseUser.getIdToken();
      if (fresh !== idToken) setIdToken(fresh);
      return fresh;
    } catch {
      return idToken;
    }
  }, [firebaseUser, idToken]);

  const signInEmail = async (email: string, password: string) => {
    const auth = getFirebaseAuth();
    if (!auth) throw new Error("Firebase Auth is not configured yet.");
    await signInWithEmailAndPassword(auth, email, password);
  };

  const signUpEmail = async (email: string, password: string, displayName: string) => {
    const auth = getFirebaseAuth();
    if (!auth) throw new Error("Firebase Auth is not configured yet.");
    const cred = await createUserWithEmailAndPassword(auth, email, password);
    if (displayName.trim()) {
      await updateProfile(cred.user, { displayName: displayName.trim() });
    }
    await loadAccount(cred.user);
  };

  const signInGoogle = async () => {
    const auth = getFirebaseAuth();
    if (!auth) throw new Error("Firebase Auth is not configured yet.");
    await signInWithPopup(auth, googleProvider);
  };

  const signOut = async () => {
    const auth = getFirebaseAuth();
    if (auth) await fbSignOut(auth);
  };

  return (
    <AuthContext.Provider
      value={{
        firebaseUser,
        profile,
        jobs,
        idToken,
        getFreshIdToken,
        loading,
        refreshAccount,
        signInEmail,
        signUpEmail,
        signInGoogle,
        signOut,
        setJobs,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
