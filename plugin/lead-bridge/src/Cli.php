<?php
declare( strict_types=1 );

namespace LeadBridge;

/** Operate the queue from the command line. */
final class Cli {

	/**
	 * Shows how many entries are stored, waiting for the CRM, or failing.
	 *
	 * ## OPTIONS
	 *
	 * [--format=<format>]
	 * : table or json.
	 * ---
	 * default: table
	 * ---
	 */
	public function status( array $args, array $assoc ): void {
		$counts = Outbox::counts();
		if ( 'json' === ( $assoc['format'] ?? 'table' ) ) {
			\WP_CLI::line( (string) wp_json_encode( $counts ) );
			return;
		}
		\WP_CLI\Utils\format_items( 'table', array( $counts ), array_keys( $counts ) );
	}

	/**
	 * Sends waiting entries to the CRM.
	 *
	 * ## OPTIONS
	 *
	 * [--all]
	 * : Also retry entries whose next attempt is not due yet.
	 */
	public function retry( array $args, array $assoc ): void {
		$result = Sync::run( empty( $assoc['all'] ) );
		\WP_CLI::success( sprintf( 'Tried %d, synced %d.', $result['tried'], $result['synced'] ) );
	}

	/** Deletes website copies of entries the CRM has held for 30 days. */
	public function purge(): void {
		\WP_CLI::success( sprintf( 'Deleted %d.', Outbox::purge_old() ) );
	}
}
