package domain

// ValidBotInvoiceAmount applies to a single XTR bot invoice, not to balances,
// refunds, gift prices or GRAM transfers.
func ValidBotInvoiceAmount(stars int64) bool {
	return stars >= 1 && stars <= 1_000_000_000
}
