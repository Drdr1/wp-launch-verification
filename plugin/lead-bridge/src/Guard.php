<?php
declare( strict_types=1 );

namespace LeadBridge;

/** Spam protection that needs no outside service: honeypot, timing, rate limit. */
final class Guard {

	public const HONEYPOT_FIELD = 'website_url';

	/** Real visitors leave the hidden field empty. Bots fill every field. */
	public static function is_bot( array $params ): bool {
		return '' !== trim( (string) ( $params[ self::HONEYPOT_FIELD ] ?? '' ) );
	}

	/** A form completed within a second or two of loading was not typed by a person. */
	public static function too_fast( int $issued ): bool {
		$min = (int) apply_filters( 'lead_bridge_min_seconds', 3 );
		return ( time() - $issued ) < $min;
	}

	/**
	 * Counts requests per visitor address in a ten-minute window.
	 *
	 * @return bool true when the caller is over the limit.
	 */
	public static function over_limit( string $bucket, int $max ): bool {
		$key   = 'lead_bridge_rl_' . md5( $bucket . '|' . self::client_ip() );
		$count = (int) get_transient( $key );
		if ( $count >= $max ) {
			return true;
		}
		set_transient( $key, $count + 1, 10 * MINUTE_IN_SECONDS );
		return false;
	}

	public static function client_ip(): string {
		// REMOTE_ADDR only. Forwarded-for headers are trivially forged; a site
		// behind a proxy or CDN sets the real address through this filter.
		$ip = isset( $_SERVER['REMOTE_ADDR'] ) ? (string) $_SERVER['REMOTE_ADDR'] : '';
		return (string) apply_filters( 'lead_bridge_client_ip', $ip );
	}

	/**
	 * Optional outside check (Cloudflare Turnstile, reCAPTCHA). Off by default;
	 * a site switches it on by returning false from this filter for bad tokens.
	 */
	public static function captcha_ok( array $params ): bool {
		return (bool) apply_filters( 'lead_bridge_captcha_ok', true, $params );
	}
}
