export function requireServiceSecret(serviceSecret: string) {
  const expected = process.env.RIZXPDF_CONVEX_SERVICE_SECRET;
  if (!expected || serviceSecret !== expected) {
    throw new Error("Unauthorized service caller");
  }
}
