package org.telegram.ui;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.Map;
import java.util.Properties;

/** Feed an artifact emitted by the native CLI fixture into the exact app gate. */
public final class PairedFlySantaFixture {
    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    public static void main(String[] args) throws Exception {
        Properties input = new Properties();
        try (var reader = Files.newBufferedReader(Path.of(args[0]))) {
            input.load(reader);
        }
        check("synthetic-native-memory".equals(input.getProperty("fixture.source")), "fixture only");
        check(FlySantaEntryContract.isQaRoute(input.getProperty("app.id"), input.getProperty("http.host")), "distinct QA identity + origin");
        check(!FlySantaEntryContract.isQaRoute("org.telegram.messenger", "flygram.up.railway.app"), "production hidden");
        check(!FlySantaEntryContract.isQaRoute(input.getProperty("app.id"), "flygram.up.railway.app"), "QA package cannot use production origin");

        long current = Long.parseLong(input.getProperty("current.user_id"));
        var fields = new HashMap<String, Object>();
        for (String key : new String[]{"user_id", "bot_id", "bot_username", "scope", "protocol"}) {
            fields.put(key, input.getProperty("capability." + key));
        }
        fields.put("ready", Boolean.valueOf(input.getProperty("capability.ready")));
        var ticket = FlySantaEntryContract.parse(fields, current);
        check(ticket != null, "native capability must be accepted only for the active fixture account");
        long peer = Long.parseLong(input.getProperty("resolved.peer_id"));
        long user = Long.parseLong(input.getProperty("resolved.user_id"));
        boolean bot = Boolean.parseBoolean(input.getProperty("resolved.bot"));
        boolean deleted = Boolean.parseBoolean(input.getProperty("resolved.deleted"));
        boolean min = Boolean.parseBoolean(input.getProperty("resolved.min"));
        check(FlySantaEntryContract.matchesPeer(ticket, current, peer, user, bot, deleted, min), "native username resolves to exact active bot");
        check(ticket.botId == Long.parseLong(input.getProperty("transport.bot_id")), "backend transport and Android therefore point at the same fixture bot");
        check(Long.parseLong(input.getProperty("transport.group_id")) < -1_000_000_000_000L, "real native supergroup peer projection");
        check(Boolean.parseBoolean(input.getProperty("transport.protected")), "protected personal message stored in native recipient history");
        check(Boolean.parseBoolean(input.getProperty("capability.outside_absent")), "native outsider response has no capability");
        check(Boolean.parseBoolean(input.getProperty("capability.revoked_absent")), "native stopped worker response has no capability");
        check(FlySantaEntryContract.parse(Map.of(), current) == null, "Android hides unavailable / revoked");
        check(FlySantaEntryContract.parse(fields, current + 1) == null, "Android hides across accounts");
        check(!FlySantaEntryContract.matchesPeer(ticket, current, peer + 1, user, bot, deleted, min), "Android denies mismatched resolved peer");
        check(!FlySantaEntryContract.matchesPeer(ticket, current, peer, user, false, deleted, min), "Android denies a human account");
        System.out.println("Paired Santa smoke passed: same native bot, gated app identity, protected fixture and no external messages");
    }
}
