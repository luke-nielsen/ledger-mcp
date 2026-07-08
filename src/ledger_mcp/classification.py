"""Map ledger entries onto a chart of accounts.

Classification is deliberately isolated from parsing so that the *accounting
meaning* of a line (which account, which statement) can be tuned independently
of how it was read from disk. The default ruleset reflects a resident/consumer
ledger viewed from the account owner's perspective:

* Charges are **expenses** (one account per fee category), so an income
  statement itemises where the money went.
* Concessions / credits are **income** in the owner's favour.
* Payments and refunds settle the outstanding balance, so they post to a single
  **liability** account (Accounts Payable) rather than the income statement.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import Account, AccountType, EntryType, RawEntry

__all__ = ["DEFAULT_PAYABLE_ACCOUNT", "ClassificationRuleset"]

DEFAULT_PAYABLE_ACCOUNT = "Accounts Payable"

# Default account type per entry type when no category override applies.
_DEFAULT_TYPE_BY_ENTRY: dict[EntryType, AccountType] = {
    EntryType.CHARGE: AccountType.EXPENSE,
    EntryType.ADJUSTMENT: AccountType.EXPENSE,
    EntryType.CREDIT: AccountType.INCOME,
    EntryType.PAYMENT: AccountType.LIABILITY,
    EntryType.REFUND: AccountType.LIABILITY,
}


@dataclass(slots=True)
class ClassificationRuleset:
    """Resolves the account an entry belongs to.

    Args:
        category_overrides: Case-insensitive ``category -> AccountType`` map that
            takes precedence over the entry-type defaults. Use this to, say,
            reclassify a "Security Deposit" charge as an asset.
        payable_account: Name of the liability account used for payments/refunds.
        account_descriptions: Optional human descriptions keyed by account name.
    """

    category_overrides: dict[str, AccountType] = field(default_factory=dict)
    payable_account: str = DEFAULT_PAYABLE_ACCOUNT
    account_descriptions: dict[str, str] = field(default_factory=dict)

    def classify(self, entry: RawEntry) -> Account:
        """Return the :class:`Account` an ``entry`` posts to."""
        override = self.category_overrides.get(entry.category.lower())
        if override is not None:
            return self._account(entry.category, override, entry.currency)

        if entry.entry_type in {EntryType.PAYMENT, EntryType.REFUND}:
            return self._account(self.payable_account, AccountType.LIABILITY, entry.currency)

        account_type = _DEFAULT_TYPE_BY_ENTRY[entry.entry_type]
        return self._account(entry.category, account_type, entry.currency)

    def _account(self, name: str, account_type: AccountType, currency: str) -> Account:
        return Account(
            name=name,
            type=account_type,
            currency=currency,
            description=self.account_descriptions.get(name),
        )
