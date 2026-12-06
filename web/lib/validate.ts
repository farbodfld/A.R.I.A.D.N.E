export const MIN_PASSWORD = 10;

export type SignupForm = { name: string; email: string; password: string; confirm: string };

/** Client side checks for a quick answer; the API checks everything again. */
export function validateSignup(f: SignupForm): string | null {
  if (!f.name.trim()) return "Enter your name.";
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.email.trim())) return "Enter a valid email address.";
  if (f.password.length < MIN_PASSWORD) return `Use at least ${MIN_PASSWORD} characters for the password.`;
  if (f.password !== f.confirm) return "The two passwords do not match.";
  return null;
}
