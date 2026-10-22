export function canUseMemberFeatures(user: { emailVerified: boolean } | null | undefined) {
  return user?.emailVerified === true
}
