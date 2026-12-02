<?php
declare( strict_types=1 );

namespace LeadBridge;

/** Moves entries from the website's outbox to the CRM. */
final class Sync {

	/**
	 * Sends one entry now. Safe to call from several requests at once.
	 *
	 * @return bool true when the CRM holds the latest answers.
	 */
	public static function push( string $token, bool $ignore_schedule = true ): bool {
		// If answers change while we are sending, go round again (a few times at most).
		for ( $round = 0; $round < 3; $round++ ) {
			$lock = Outbox::claim( $token, $ignore_schedule );
			if ( null === $lock ) {
				$row = Outbox::get( $token );
				return null !== $row && (int) $row['synced_rev'] >= (int) $row['rev'];
			}
			$row = Outbox::get( $token );
			if ( null === $row ) {
				return false;
			}
			$rev = (int) $row['rev'];

			try {
				$crm_row                = json_decode( (string) $row['payload'], true, 16, JSON_THROW_ON_ERROR );
				$crm_row['source_page'] = (string) $row['source_page'];
				$crm_row['form_name']   = (string) $row['form'];
				$crm_row['status']      = (string) $row['status'];
				if ( 'complete' === $row['status'] ) {
					$crm_row['assigned_to'] = Forms::assignee( $crm_row );
				}

				$crm = new Crm();
				if ( empty( $row['crm_id'] ) ) {
					$crm_id = $crm->insert( $crm_row );
					Outbox::remember_crm_id( $token, $lock, $crm_id );
				} else {
					$crm->update( (int) $row['crm_id'], $crm_row );
				}
				$crm->close();
				Outbox::mark_synced( $token, $lock, $rev );
			} catch ( \Throwable $e ) {
				Outbox::mark_failed( $token, $lock, $e->getMessage() );
				do_action( 'lead_bridge_sync_failed', $token, $e->getMessage() );
				return false;
			}
		}
		$row = Outbox::get( $token );
		return null !== $row && (int) $row['synced_rev'] >= (int) $row['rev'];
	}

	/** Cron entry point: retry what is due. */
	public static function run_due(): array {
		return self::run( true );
	}

	/** @return array{tried:int, synced:int} */
	public static function run( bool $only_due ): array {
		$tried  = 0;
		$synced = 0;
		foreach ( Outbox::pending_tokens( $only_due ) as $token ) {
			++$tried;
			if ( self::push( $token, ! $only_due ) ) {
				++$synced;
			}
		}
		return compact( 'tried', 'synced' );
	}
}
