<?php
declare( strict_types=1 );

namespace LeadBridge;

/**
 * Every entry is written here first, on the website's own database, and only
 * then sent to the CRM. If the CRM is down, the lead is already safe here and
 * is retried until it lands.
 */
final class Outbox {

	public const KEEP_DAYS = 30;

	public static function table(): string {
		global $wpdb;
		return $wpdb->prefix . 'lead_bridge_outbox';
	}

	public static function install(): void {
		global $wpdb;
		require_once ABSPATH . 'wp-admin/includes/upgrade.php';
		$table   = self::table();
		$charset = $wpdb->get_charset_collate();
		dbDelta(
			"CREATE TABLE {$table} (
				token char(32) NOT NULL,
				form varchar(40) NOT NULL,
				payload longtext NOT NULL,
				source_page varchar(500) NOT NULL DEFAULT '',
				status varchar(10) NOT NULL DEFAULT 'partial',
				rev int unsigned NOT NULL DEFAULT 1,
				synced_rev int unsigned NOT NULL DEFAULT 0,
				crm_id bigint unsigned DEFAULT NULL,
				attempts int unsigned NOT NULL DEFAULT 0,
				last_error text DEFAULT NULL,
				next_attempt datetime DEFAULT NULL,
				lock_id char(16) DEFAULT NULL,
				locked_until datetime DEFAULT NULL,
				emailed tinyint(1) NOT NULL DEFAULT 0,
				thanks_key char(24) NOT NULL DEFAULT '',
				created_at datetime NOT NULL,
				updated_at datetime NOT NULL,
				completed_at datetime DEFAULT NULL,
				PRIMARY KEY  (token),
				KEY pending (synced_rev, next_attempt),
				KEY thanks_key (thanks_key)
			) {$charset};"
		);
	}

	/**
	 * Saves a partial or completed entry.
	 *
	 * Rules, enforced in one SQL statement so two requests cannot race:
	 *  - a completed entry is final: a late partial, or a second click on
	 *    Submit, changes nothing;
	 *  - anything else replaces the stored answers and bumps the revision.
	 *
	 * @param array<string,string> $row CRM columns.
	 */
	public static function save( string $token, string $form, array $row, string $source_page, bool $complete ): void {
		global $wpdb;
		$table  = self::table();
		$now    = current_time( 'mysql', true );
		$status = $complete ? 'complete' : 'partial';
		$json   = wp_json_encode( $row );

		// MySQL applies these assignments left to right, and each one sees the
		// values already assigned before it. "status" is therefore changed last,
		// so every earlier line still sees the status the row had before.
		$wpdb->query(
			$wpdb->prepare(
				"INSERT INTO {$table}
					(token, form, payload, source_page, status, rev, thanks_key, created_at, updated_at, completed_at)
				 VALUES (%s, %s, %s, %s, %s, 1, %s, %s, %s, IF(%s = 'complete', %s, NULL))
				 ON DUPLICATE KEY UPDATE
					payload      = IF(status = 'complete', payload, VALUES(payload)),
					source_page  = IF(status = 'complete', source_page, VALUES(source_page)),
					rev          = IF(status = 'complete', rev, rev + 1),
					updated_at   = IF(status = 'complete', updated_at, VALUES(updated_at)),
					completed_at = IF(status = 'complete', completed_at, VALUES(completed_at)),
					status       = IF(status = 'complete', 'complete', VALUES(status))",
				$token,
				$form,
				$json,
				$source_page,
				$status,
				bin2hex( random_bytes( 12 ) ),
				$now,
				$now,
				$status,
				$now
			)
		);
	}

	/** @return array<string,mixed>|null */
	public static function get( string $token ): ?array {
		global $wpdb;
		$table = self::table();
		$row   = $wpdb->get_row( $wpdb->prepare( "SELECT * FROM {$table} WHERE token = %s", $token ), ARRAY_A );
		return $row ?: null;
	}

	/** @return array<string,mixed>|null */
	public static function by_thanks_key( string $key ): ?array {
		global $wpdb;
		if ( 1 !== preg_match( '/^[a-f0-9]{24}$/', $key ) ) {
			return null;
		}
		$table = self::table();
		$row   = $wpdb->get_row(
			$wpdb->prepare( "SELECT * FROM {$table} WHERE thanks_key = %s AND status = 'complete'", $key ),
			ARRAY_A
		);
		return $row ?: null;
	}

	/**
	 * Takes the sending lock for one entry. Only one request can hold it, so
	 * two requests can never both create the CRM record.
	 */
	public static function claim( string $token, bool $ignore_schedule = true ): ?string {
		global $wpdb;
		$table = self::table();
		$lock  = bin2hex( random_bytes( 8 ) );
		$due   = $ignore_schedule ? '' : 'AND (next_attempt IS NULL OR next_attempt <= UTC_TIMESTAMP())';
		$rows  = $wpdb->query(
			$wpdb->prepare(
				"UPDATE {$table}
				    SET lock_id = %s, locked_until = DATE_ADD(UTC_TIMESTAMP(), INTERVAL 30 SECOND)
				  WHERE token = %s AND synced_rev < rev
				    AND (locked_until IS NULL OR locked_until < UTC_TIMESTAMP()) {$due}",
				$lock,
				$token
			)
		);
		return 1 === $rows ? $lock : null;
	}

	public static function remember_crm_id( string $token, string $lock, int $crm_id ): void {
		global $wpdb;
		$wpdb->query(
			$wpdb->prepare( 'UPDATE ' . self::table() . ' SET crm_id = %d WHERE token = %s AND lock_id = %s', $crm_id, $token, $lock )
		);
	}

	public static function mark_synced( string $token, string $lock, int $rev ): void {
		global $wpdb;
		$wpdb->query(
			$wpdb->prepare(
				'UPDATE ' . self::table() . '
				    SET synced_rev = %d, attempts = 0, last_error = NULL, next_attempt = NULL, lock_id = NULL, locked_until = NULL
				  WHERE token = %s AND lock_id = %s',
				$rev,
				$token,
				$lock
			)
		);
	}

	public static function mark_failed( string $token, string $lock, string $error ): void {
		global $wpdb;
		// Wait longer after each failure: 1, 5, 15, then 60 minutes.
		$wpdb->query(
			$wpdb->prepare(
				'UPDATE ' . self::table() . '
				    SET attempts = attempts + 1,
				        last_error = %s,
				        next_attempt = DATE_ADD(UTC_TIMESTAMP(), INTERVAL ELT(LEAST(attempts, 4), 1, 5, 15, 60) MINUTE),
				        lock_id = NULL, locked_until = NULL
				  WHERE token = %s AND lock_id = %s',
				mb_substr( $error, 0, 500 ),
				$token,
				$lock
			)
		);
	}

	/** Returns true only for the one caller that should send the emails. */
	public static function claim_emails( string $token ): bool {
		global $wpdb;
		$rows = $wpdb->query(
			$wpdb->prepare(
				'UPDATE ' . self::table() . " SET emailed = 1 WHERE token = %s AND status = 'complete' AND emailed = 0",
				$token
			)
		);
		return 1 === $rows;
	}

	/** @return string[] tokens still waiting to reach the CRM */
	public static function pending_tokens( bool $only_due ): array {
		global $wpdb;
		$table = self::table();
		$due   = $only_due ? 'AND (next_attempt IS NULL OR next_attempt <= UTC_TIMESTAMP())' : '';
		return $wpdb->get_col( "SELECT token FROM {$table} WHERE synced_rev < rev {$due} ORDER BY updated_at ASC LIMIT 200" );
	}

	/** @return array{total:int, pending:int, failing:int, complete:int} */
	public static function counts(): array {
		global $wpdb;
		$table = self::table();
		$row   = $wpdb->get_row(
			"SELECT COUNT(*) total,
			        COALESCE(SUM(synced_rev < rev), 0) pending,
			        COALESCE(SUM(synced_rev < rev AND attempts > 0), 0) failing,
			        COALESCE(SUM(status = 'complete'), 0) complete
			   FROM {$table}",
			ARRAY_A
		);
		return array_map( 'intval', $row );
	}

	/**
	 * The website copy holds personal data, so it is deleted once the CRM has
	 * had it for KEEP_DAYS. Entries that never reached the CRM are kept.
	 */
	public static function purge_old(): int {
		global $wpdb;
		$table = self::table();
		return (int) $wpdb->query(
			$wpdb->prepare(
				"DELETE FROM {$table} WHERE synced_rev = rev AND updated_at < DATE_SUB(UTC_TIMESTAMP(), INTERVAL %d DAY)",
				(int) apply_filters( 'lead_bridge_keep_days', self::KEEP_DAYS )
			)
		);
	}
}
