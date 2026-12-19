import assert from 'node:assert/strict';
import { test } from 'node:test';
import { brandOwnUiString } from './ui-branding.ts';

test('known app-owned copy displays FlyGram', () => {
  assert.equal(brandOwnUiString('AuthTitle', 'Telegram'), 'FlyGram');
  assert.equal(brandOwnUiString('TelegramPremium', 'Telegram Premium'), 'FlyGram Premium');
  assert.equal(
    brandOwnUiString('SettingsPasscodeStart1', 'Lock Telegram Web A.'),
    'Lock FlyGram Web.',
  );
  assert.equal(brandOwnUiString('StarGiftInfoTitle', 'Подарки RiseGram'), 'Подарки FlyGram');
});

test('real Telegram integrations and identifiers keep their names', () => {
  for (const key of ['MenuTelegramFaq', 'TelegramFeaturesUsername', 'GiftWithdrawDescription']) {
    assert.equal(brandOwnUiString(key, 'Telegram'), 'Telegram');
  }
  assert.equal(brandOwnUiString('UserContent', 'RiseGram'), 'RiseGram');
  assert.equal(
    brandOwnUiString('UsernameHelp',
      'Use RiseGram @RiseGram https://Telegram.org/Telegram https://t.me/RiseGram telegram.org {Telegram} TelegramTips'),
    'Use FlyGram @RiseGram https://Telegram.org/Telegram https://t.me/RiseGram telegram.org {Telegram} TelegramTips',
  );
  assert.equal(brandOwnUiString('AuthTitle', 'НеTelegram'), 'НеTelegram');
});
