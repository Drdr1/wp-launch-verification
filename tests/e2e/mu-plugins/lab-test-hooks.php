<?php
/**
 * Test-only hooks. Never install this on a real site.
 *
 * - Emails are written to wp-content/lab-mail.log and not sent.
 * - A test can pretend to be a different visitor with the X-Test-Client header.
 * - The "typed too fast" check is shortened to one second to keep tests quick.
 */

if ( 'local' !== wp_get_environment_type() ) {
	return;
}

add_filter(
	'pre_wp_mail',
	static function ( $short_circuit, array $atts ) {
		$line = wp_json_encode(
			array(
				'to'      => $atts['to'],
				'subject' => $atts['subject'],
				'message' => $atts['message'],
				'headers' => $atts['headers'],
			)
		);
		file_put_contents( WP_CONTENT_DIR . '/lab-mail.log', $line . "\n", FILE_APPEND | LOCK_EX );
		return true;
	},
	10,
	2
);

add_filter(
	'lead_bridge_client_ip',
	static function ( string $ip ): string {
		return isset( $_SERVER['HTTP_X_TEST_CLIENT'] ) ? 'test-' . sanitize_key( $_SERVER['HTTP_X_TEST_CLIENT'] ) : $ip;
	}
);

add_filter( 'lead_bridge_min_seconds', static fn(): int => 1 );
