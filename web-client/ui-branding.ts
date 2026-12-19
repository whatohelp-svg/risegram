// Brand only first-party UI messages. Values inserted later (usernames, chat
// names, gift titles) and real third-party links/credits are not rewritten.
const OWN_UI_KEYS = new Set([
  'Telegram', 'AuthTitle', 'LoginQRTitle', 'LoginQRHelp1', 'SentAppCode',
  'MessageUnsupported', 'UpdateTelegram', 'ContactJoined', 'ActionUserRegistered',
  'UsernameHelp', 'UserInfoBlockConfirmationTitle', 'SettingsPasscodeStart1', 'SettingsPasscodeStart2',
  'ContactsPhoneNumberNotRegistred', 'ActionSuggestedPhotoYou', 'ActionSuggestedPhoto',
  'StoryUnsupported', 'StarGiftInfoTitle', 'GiftUpgradeTransferableDescription',
  'GiftPeerUpgradeTransferableDescription', 'GiftValueForSaleOnTelegram',
  'GiftAuctionForSaleOnTelegram', 'RatingReflectsActivity', 'RatingYourReflectsActivity',
  'RatingGiftsFromTelegram', 'RatingGiftsFromTelegramDesc', 'CreditsBoxHistoryEntryGiftOutAbout',
  'GiftStarsOutgoing', 'TelegramPremium', 'PremiumPreviewProfileBadgeDescription',
  'TelegramPremiumUserDialogTitle', 'TelegramPremiumUserDialogSubtitle',
  'TelegramPremiumSubscribedSubtitle', 'TelegramPremiumSubtitle',
  'LimitReachedChatInFolders', 'LimitReachedFileSize', 'LimitReachedFolders',
  'LimitReachedPinDialogs', 'LimitReachedPublicLinks', 'LimitReachedCommunities',
  'PremiumLimitAccountsNoPremium', 'PremiumLimitAccounts', 'MessageScheduledRepeatPremium',
  'PrivacySubscribeToTelegramPremium', 'UnlockButtonTitle', 'InviteBlockedPremiumButton',
  'StealthModeDescriptionPremium',
]);

// Preserve schemes, bare web hosts, @handles and interpolation placeholders
// byte-for-byte, even if a remotely localized UI message includes one.
const PROTECTED = /((?:[a-z][a-z\d+.-]*:\/\/|\b(?:[a-z\d-]+\.)+[a-z]{2,}\b)[^\s<>"')\]]*|@[\w]+|\{[^{}]+\})/gi;
const APP_BRANDS = /(?<![\p{L}\p{N}_])(?:Telegram Web A|Telegram|RiseGram|РайзГрам)(?![\p{L}\p{N}_])/giu;

export function brandOwnUiString(key: string, value: string): string {
  if (!OWN_UI_KEYS.has(key)) return value;

  return value.split(PROTECTED).map((part, index) => {
    if (index % 2) return part;
    return part.replace(APP_BRANDS, (match) => (
      match.toLowerCase() === 'telegram web a' ? 'FlyGram Web' : 'FlyGram'
    ));
  }).join('');
}
