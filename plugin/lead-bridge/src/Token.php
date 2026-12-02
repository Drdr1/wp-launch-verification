<?php
declare( strict_types=1 );

namespace LeadBridge;

/**
 * One token per visitor per form fill. It is the key that makes a partial
 * entry and the completed submission the same record.
 *
 * The site signs the token, so a script cannot invent tokens to flood the CRM.
 */
final class Token {

	public const MAX_AGE = DAY_IN_SECONDS;

	/** @return array{token:string, issued:int, sig:string} */
	public static function issue(): array {
		$token  = bin2hex( random_bytes( 16 ) );
		$issued = time();
		return array(
			'token'  => $token,
			'issued' => $issued,
			'sig'    => self::sign( $token, $issued ),
		);
	}

	public static function valid( string $token, int $issued, string $sig ): bool {
		if ( 1 !== preg_match( '/^[a-f0-9]{32}$/', $token ) ) {
			return false;
		}
		if ( $issued > time() + 60 || time() - $issued > self::MAX_AGE ) {
			return false;
		}
		return hash_equals( self::sign( $token, $issued ), $sig );
	}

	private static function sign( string $token, int $issued ): string {
		return hash_hmac( 'sha256', $token . '|' . $issued, wp_salt( 'auth' ) );
	}
}
