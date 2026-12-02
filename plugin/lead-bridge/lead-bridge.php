<?php
/**
 * Plugin Name: Lead Bridge
 * Description: Sends website inquiries (partial and completed) to an external CRM database as one record, without losing a lead when the CRM is unreachable.
 * Version: 1.0.0
 * Requires PHP: 8.0
 * License: MIT
 */

declare( strict_types=1 );

namespace LeadBridge;

if ( ! defined( 'ABSPATH' ) ) {
	exit;
}

const VERSION      = '1.0.0';
const CRON_RETRY   = 'lead_bridge_retry';
const CRON_PURGE   = 'lead_bridge_purge';
const REST_NS      = 'lead-bridge/v1';

foreach ( array( 'Forms', 'Token', 'Outbox', 'Crm', 'Sync', 'Mailer', 'Guard', 'Rest', 'Frontend' ) as $lead_bridge_class ) {
	require_once __DIR__ . '/src/' . $lead_bridge_class . '.php';
}

register_activation_hook(
	__FILE__,
	static function (): void {
		Outbox::install();
		if ( ! wp_next_scheduled( CRON_RETRY ) ) {
			wp_schedule_event( time() + 300, 'lead_bridge_5min', CRON_RETRY );
		}
		if ( ! wp_next_scheduled( CRON_PURGE ) ) {
			wp_schedule_event( time() + DAY_IN_SECONDS, 'daily', CRON_PURGE );
		}
	}
);

register_deactivation_hook(
	__FILE__,
	static function (): void {
		wp_clear_scheduled_hook( CRON_RETRY );
		wp_clear_scheduled_hook( CRON_PURGE );
	}
);

add_filter(
	'cron_schedules',
	static function ( array $schedules ): array {
		$schedules['lead_bridge_5min'] = array(
			'interval' => 300,
			'display'  => 'Every 5 minutes (Lead Bridge)',
		);
		return $schedules;
	}
);

add_action( CRON_RETRY, array( Sync::class, 'run_due' ) );
add_action( CRON_PURGE, array( Outbox::class, 'purge_old' ) );
add_action( 'rest_api_init', array( Rest::class, 'register' ) );
add_action( 'init', array( Frontend::class, 'register' ) );

if ( defined( 'WP_CLI' ) && WP_CLI ) {
	require_once __DIR__ . '/src/Cli.php';
	\WP_CLI::add_command( 'lead-bridge', Cli::class );
}
