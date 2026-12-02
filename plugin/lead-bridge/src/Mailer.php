<?php
declare( strict_types=1 );

namespace LeadBridge;

/** The two emails sent once per completed inquiry: admin and lead assignment. */
final class Mailer {

	/** @param array<string,mixed> $entry outbox row */
	public static function send_for( array $entry ): void {
		$row = json_decode( (string) $entry['payload'], true );
		if ( ! is_array( $row ) ) {
			return;
		}
		$name    = trim( ( $row['first_name'] ?? '' ) . ' ' . ( $row['last_name'] ?? '' ) );
		$lines   = array();
		$lines[] = 'Form: ' . $entry['form'];
		$lines[] = 'Page: ' . $entry['source_page'];
		foreach ( $row as $column => $value ) {
			if ( '' !== (string) $value ) {
				$lines[] = ucfirst( str_replace( '_', ' ', (string) $column ) ) . ': ' . $value;
			}
		}
		$body = implode( "\n", $lines );

		$headers = array();
		$email   = (string) ( $row['email'] ?? '' );
		// The visitor's address goes in Reply-To only if it is a clean single
		// address, so a crafted value cannot add headers of its own.
		if ( is_email( $email ) && ! preg_match( '/[\r\n,;]/', $email ) ) {
			$headers[] = 'Reply-To: ' . $email;
		}

		$subject = sprintf( 'New inquiry from %s', '' !== $name ? $name : 'the website' );
		$subject = str_replace( array( "\r", "\n" ), ' ', $subject );

		wp_mail( Forms::admin_email(), $subject, $body, $headers );

		$assignee = Forms::assignee( $row );
		if ( $assignee !== Forms::admin_email() ) {
			wp_mail( $assignee, '[Assigned to you] ' . $subject, $body, $headers );
		}
	}
}
