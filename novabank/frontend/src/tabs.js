/** Which tabs a user sees. Pure function so it is trivially testable. */
export function tabsFor(user) {
  if (user?.role === "teller") return [["acct", "Account Transfer"]];
  return [["dash", "Dashboard"], ["assistant", "🤖 Assistant"], ["ben", "Add Beneficiary"], ["pay", "Transfer to Beneficiary"], ["acct", "Account Transfer"]];
}
