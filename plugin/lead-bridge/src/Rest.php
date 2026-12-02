<?php
declare( strict_types=1 );

namespace LeadBridge;

/**
 * Two endpoints:
 *   POST /start  gives the visitor a signed token for this form fill;
 *   POST /entry  saves a partial or completed entry under that token.
 */
final class Rest {

	public static function register(): void {
		register_rest_route(
			REST_NS,
			'/start',
			array(
				'methods'             => 'POST',
				'permission_callback' => '__return_true',
				'callback'            => array( self::class, 'start' ),
			)
		);
		register_rest_route(
			REST_NS,
			'/entry',
			array(
				'methods'             => 'POST',
				'permission_callback' => '__return_true',
				'callback'            => array( self::class, 'entry' ),
			)
		);
	}

	public static function start(): \WP_REST_Response {
		if ( Guard::over_limit( 'start', (int) apply_filters( 'lead_bridge_max_starts', 10 ) ) ) {
			return new \WP_REST_Response( array( 'error' => 'Too many requests. Please try again in a few minutes.' ), 429 );
		}
		return self::no_cache( new \WP_REST_Response( Token::issue(), 200 ) );
	}

	public static function entry( \WP_REST_Request $request ): \WP_REST_Response {
		$p        = (array) $request->get_json_params();
		$token    = (string) ( $p['token'] ?? '' );
		$issued   = (int) ( $p['issued'] ?? 0 );
		$sig      = (string) ( $p['sig'] ?? '' );
		$form     = (string) ( $p['form'] ?? '' );
		$complete = ! empty( $p['complete'] );
		$fields   = is_array( $p['fields'] ?? null ) ? $p['fields'] : array();

		if ( ! Token::valid( $token, $issued, $sig ) ) {
			return new \WP_REST_Response( array( 'error' => 'This form has expired. Please reload the page and try again.' ), 403 );
		}
		if ( ! isset( Forms::all()[ $form ] ) ) {
			return new \WP_REST_Response( array( 'error' => 'Unknown form.' ), 400 );
		}
		if ( Guard::over_limit( 'entry', (int) apply_filters( 'lead_bridge_max_entries', 120 ) ) ) {
			return new \WP_REST_Response( array( 'error' => 'Too many requests. Please try again in a few minutes.' ), 429 );
		}

		// Bots get the same answer a real visitor would, and nothing is stored.
		if ( Guard::is_bot( $p ) || ( $complete && Guard::too_fast( $issued ) ) ) {
			return self::no_cache( new \WP_REST_Response( array( 'ok' => true, 'redirect' => self::thanks_url( '' ) ), 200 ) );
		}
		if ( $complete && ! Guard::captcha_ok( $p ) ) {
			return new \WP_REST_Response( array( 'error' => 'Please complete the verification and try again.' ), 403 );
		}

		$mapped = Forms::map( $form, $fields, $complete );
		if ( $complete && $mapped['errors'] ) {
			return new \WP_REST_Response( array( 'error' => 'Please check the form.', 'fields' => $mapped['errors'] ), 422 );
		}
		// Nothing worth keeping until the visitor has typed something.
		if ( ! $complete && '' === implode( '', $mapped['row'] ) ) {
			return self::no_cache( new \WP_REST_Response( array( 'ok' => true ), 200 ) );
		}

		Outbox::save( $token, $form, $mapped['row'], self::source_page( $p ), $complete );

		// Try the CRM straight away. If it is down the entry stays queued and
		// the visitor still gets a normal answer.
		$synced = Sync::push( $token );

		$entry = Outbox::get( $token );
		if ( null === $entry ) {
			return new \WP_REST_Response( array( 'error' => 'Could not save. Please try again.' ), 500 );
		}
		$done = 'complete' === $entry['status'];
		if ( $done && Outbox::claim_emails( $token ) ) {
			Mailer::send_for( $entry );
		}

		$body = array( 'ok' => true, 'saved' => $done ? 'complete' : 'partial', 'queued' => ! $synced );
		if ( $done ) {
			$body['redirect'] = self::thanks_url( (string) $entry['thanks_key'] );
		}
		return self::no_cache( new \WP_REST_Response( $body, 200 ) );
	}

	/** The page the inquiry came from: path and query of this site only. */
	private static function source_page( array $p ): string {
		$url  = (string) ( $p['page'] ?? '' );
		$home = wp_parse_url( home_url(), PHP_URL_HOST );
		$bits = wp_parse_url( $url );
		if ( ! is_array( $bits ) || ( isset( $bits['host'] ) && $bits['host'] !== $home ) ) {
			return '';
		}
		$path = ( $bits['path'] ?? '/' ) . ( isset( $bits['query'] ) ? '?' . $bits['query'] : '' );
		return mb_substr( sanitize_text_field( $path ), 0, 500 );
	}

	private static function thanks_url( string $key ): string {
		$base = (string) apply_filters( 'lead_bridge_thanks_url', home_url( '/thank-you/' ) );
		return '' === $key ? $base : add_query_arg( 'lb', $key, $base );
	}

	private static function no_cache( \WP_REST_Response $response ): \WP_REST_Response {
		$response->header( 'Cache-Control', 'no-store' );
		return $response;
	}
}
