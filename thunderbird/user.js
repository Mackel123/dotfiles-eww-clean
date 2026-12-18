// Thunderbird background monitoring without tray icons.
user_pref("mail.biff.show_alert", false);
user_pref("mail.biff.use_system_alert", true);
user_pref("mail.biff.show_tray_icon", false);
user_pref("mail.biff.show_tray_icon_always", false);

// IMAP accounts: use server push (IDLE) instead of scheduled polling.
user_pref("mail.server.server2.use_idle", true);
user_pref("mail.server.server4.use_idle", true);
user_pref("mail.server.server5.use_idle", true);
user_pref("mail.server.server7.use_idle", true);
