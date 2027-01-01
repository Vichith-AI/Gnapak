"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

/** People who are signed out see the sign-in form here. Everyone else goes home. */
export default function LoginPage() {
  const router = useRouter();
  useEffect(() => router.replace("/"), [router]);
  return null;
}
