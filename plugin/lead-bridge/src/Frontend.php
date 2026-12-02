<?php
declare( strict_types=1 );

namespace LeadBridge;

/** The form and thank-you shortcodes. */
final class Frontend {

	public const THANKS_WINDOW = 30 * MINUTE_IN_SECONDS;

	public static function register(): void {
		add_shortcode( 'lead_bridge_form', array( self::class, 'form' ) );
		add_shortcode( 'lead_bridge_thanks', array( self::class, 'thanks' ) );
	}

	/** @param array<string,string>|string $atts */
	public static function form( $atts ): string {
		$atts = shortcode_atts( array( 'form' => 'contact' ), (array) $atts );
		$name = sanitize_key( $atts['form'] );
		$spec = Forms::all()[ $name ] ?? null;
		if ( null === $spec ) {
			return '';
		}
		wp_enqueue_script( 'lead-bridge', plugins_url( 'assets/lead-bridge.js', __DIR__ ), array(), VERSION, true );
		wp_localize_script( 'lead-bridge', 'LeadBridge', array( 'root' => esc_url_raw( rest_url( REST_NS ) ) ) );

		$html = sprintf( '<form class="lead-bridge-form" data-form="%s" novalidate>', esc_attr( $name ) );
		foreach ( $spec as $field => $def ) {
			$id    = 'lb-' . $name . '-' . $field;
			$req   = $def['required'] ? ' required aria-required="true"' : '';
			$html .= sprintf( '<p class="lb-field"><label for="%s">%s%s</label>', esc_attr( $id ), esc_html( $def['label'] ), $def['required'] ? ' <span aria-hidden="true">*</span>' : '' );
			if ( 'textarea' === $def['type'] ) {
				$html .= sprintf( '<textarea id="%s" name="%s" rows="5" maxlength="%d"%s></textarea>', esc_attr( $id ), esc_attr( $field ), $def['max'], $req );
			} else {
				$type  = in_array( $def['type'], array( 'email', 'tel' ), true ) ? $def['type'] : 'text';
				$html .= sprintf( '<input id="%s" name="%s" type="%s" maxlength="%d"%s>', esc_attr( $id ), esc_attr( $field ), esc_attr( $type ), $def['max'], $req );
			}
			$html .= sprintf( '<span class="lb-error" id="%s-error" role="alert"></span></p>', esc_attr( $id ) );
		}
		// Honeypot: hidden from people and from screen readers, visible to bots.
		$html .= sprintf(
			'<p style="position:absolute;left:-9999px" aria-hidden="true"><label>Leave this empty <input type="text" name="%s" tabindex="-1" autocomplete="off"></label></p>',
			esc_attr( Guard::HONEYPOT_FIELD )
		);
		$html .= '<p><button type="submit">Send</button> <span class="lb-status" role="status"></span></p></form>';
		return $html;
	}

	/**
	 * Fires the GA4 lead event through Tag Manager's dataLayer.
	 *
	 * It fires only for a real, just-completed inquiry, and once: opening the
	 * thank-you page directly, reloading it, or opening an old link does nothing.
	 */
	public static function thanks(): string {
		$key   = isset( $_GET['lb'] ) ? sanitize_text_field( wp_unslash( (string) $_GET['lb'] ) ) : ''; // phpcs:ignore WordPress.Security.NonceVerification.Recommended
		$entry = '' !== $key ? Outbox::by_thanks_key( $key ) : null;
		$html  = '<p class="lead-bridge-thanks">Thank you. We have your inquiry and will be in touch.</p>';
		if ( null === $entry || empty( $entry['completed_at'] ) ) {
			return $html;
		}
		if ( time() - (int) strtotime( $entry['completed_at'] . ' UTC' ) > self::THANKS_WINDOW ) {
			return $html;
		}
		$event = array(
			'event'            => 'generate_lead',
			'form_name'        => (string) $entry['form'],
			'lead_source_page' => (string) $entry['source_page'],
		);
		$html .= sprintf(
			'<script>(function(){var k=%s;try{if(sessionStorage.getItem(k)){return;}sessionStorage.setItem(k,"1");}catch(e){}window.dataLayer=window.dataLayer||[];window.dataLayer.push(%s);})();</script>',
			wp_json_encode( 'lb_thanks_' . $key ),
			wp_json_encode( $event )
		);
		return $html;
	}
}
