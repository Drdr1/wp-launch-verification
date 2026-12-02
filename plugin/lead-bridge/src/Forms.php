<?php
declare( strict_types=1 );

namespace LeadBridge;

/**
 * The one place that says which form field goes to which CRM column.
 *
 * When the forms or the CRM change, this table is what gets edited.
 */
final class Forms {

	/**
	 * @return array<string, array<string, array{column:string, label:string, type:string, required:bool, max:int}>>
	 */
	public static function all(): array {
		$forms = array(
			'contact' => array(
				'first_name' => self::field( 'first_name', 'First name', 'text', true, 100 ),
				'last_name'  => self::field( 'last_name', 'Last name', 'text', true, 100 ),
				'email'      => self::field( 'email', 'Email', 'email', true, 190 ),
				'phone'      => self::field( 'phone', 'Phone', 'tel', false, 40 ),
				'company'    => self::field( 'company', 'Company', 'text', false, 190 ),
				'service'    => self::field( 'service', 'What do you need help with?', 'slug', false, 60 ),
				'message'    => self::field( 'notes', 'Tell us about your project', 'textarea', false, 5000 ),
			),
			'short'   => array(
				'name'  => self::field( 'first_name', 'Name', 'text', true, 100 ),
				'email' => self::field( 'email', 'Email', 'email', true, 190 ),
				'phone' => self::field( 'phone', 'Phone', 'tel', false, 40 ),
			),
		);
		return apply_filters( 'lead_bridge_forms', $forms );
	}

	/** Who gets the lead-assignment email, by the "service" answer. */
	public static function assignee( array $crm_row ): string {
		$map = apply_filters(
			'lead_bridge_assignees',
			array(
				'business-plan' => 'plans@example.test',
				'pitch-deck'    => 'decks@example.test',
			)
		);
		$service = (string) ( $crm_row['service'] ?? '' );
		$email   = $map[ $service ] ?? self::admin_email();
		return is_email( $email ) ? $email : self::admin_email();
	}

	public static function admin_email(): string {
		$email = defined( 'LEAD_BRIDGE_ADMIN_EMAIL' ) ? (string) LEAD_BRIDGE_ADMIN_EMAIL : (string) get_option( 'admin_email' );
		return $email;
	}

	/**
	 * Turns raw submitted fields into CRM columns. Unknown fields are dropped.
	 *
	 * @param array<string,mixed> $raw
	 * @return array{row: array<string,string>, errors: array<string,string>}
	 */
	public static function map( string $form, array $raw, bool $complete ): array {
		$spec   = self::all()[ $form ] ?? array();
		$row    = array();
		$errors = array();

		foreach ( $spec as $name => $def ) {
			$value = $raw[ $name ] ?? '';
			$value = is_scalar( $value ) ? (string) $value : '';
			$value = self::clean( $value, $def['type'], $def['max'] );

			if ( 'email' === $def['type'] && '' !== $value && ! is_email( $value ) ) {
				if ( $complete ) {
					$errors[ $name ] = 'Please enter a valid email address.';
				}
				$value = '';
			}
			if ( $complete && $def['required'] && '' === $value && ! isset( $errors[ $name ] ) ) {
				$errors[ $name ] = sprintf( '%s is required.', $def['label'] );
			}
			$row[ $def['column'] ] = $value;
		}
		return array(
			'row'    => $row,
			'errors' => $errors,
		);
	}

	private static function clean( string $value, string $type, int $max ): string {
		$value = wp_check_invalid_utf8( $value );
		switch ( $type ) {
			case 'textarea':
				$value = sanitize_textarea_field( $value );
				break;
			case 'email':
				$value = sanitize_email( $value );
				break;
			case 'slug':
				$value = sanitize_title( $value );
				break;
			case 'tel':
				$value = preg_replace( '/[^0-9+()\-. x]/i', '', $value ) ?? '';
				break;
			default:
				$value = sanitize_text_field( $value );
		}
		return function_exists( 'mb_substr' ) ? mb_substr( $value, 0, $max ) : substr( $value, 0, $max );
	}

	/** @return array{column:string, label:string, type:string, required:bool, max:int} */
	private static function field( string $column, string $label, string $type, bool $required, int $max ): array {
		return compact( 'column', 'label', 'type', 'required', 'max' );
	}
}
