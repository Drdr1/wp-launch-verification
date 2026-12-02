<?php
declare( strict_types=1 );

namespace LeadBridge;

/**
 * The only code that talks to the CRM database.
 *
 * Credentials come from wp-config.php constants and never reach the browser.
 * All values go through prepared statements, and only the columns listed
 * below can be written.
 */
final class Crm {

	private const TABLE   = 'inquiries';
	private const COLUMNS = array( 'first_name', 'last_name', 'email', 'phone', 'company', 'service', 'notes', 'source_page', 'form_name', 'status', 'assigned_to' );

	private \mysqli $db;

	/** @throws \RuntimeException when the CRM cannot be reached. */
	public function __construct() {
		foreach ( array( 'HOST', 'NAME', 'USER', 'PASSWORD' ) as $key ) {
			if ( ! defined( 'LEAD_BRIDGE_CRM_' . $key ) ) {
				throw new \RuntimeException( 'CRM connection is not configured (LEAD_BRIDGE_CRM_' . $key . ').' );
			}
		}
		$host = (string) LEAD_BRIDGE_CRM_HOST;
		$port = 3306;
		if ( str_contains( $host, ':' ) ) {
			list( $host, $port ) = explode( ':', $host, 2 );
			$port                = (int) $port;
		}

		mysqli_report( MYSQLI_REPORT_OFF );
		$db = mysqli_init();
		if ( false === $db ) {
			throw new \RuntimeException( 'Could not start a CRM connection.' );
		}
		// A slow CRM must not make the visitor's form hang.
		$db->options( MYSQLI_OPT_CONNECT_TIMEOUT, 3 );
		$db->options( MYSQLI_OPT_READ_TIMEOUT, 5 );
		$flags = defined( 'LEAD_BRIDGE_CRM_SSL' ) && LEAD_BRIDGE_CRM_SSL ? MYSQLI_CLIENT_SSL : 0;
		if ( ! @$db->real_connect( $host, (string) LEAD_BRIDGE_CRM_USER, (string) LEAD_BRIDGE_CRM_PASSWORD, (string) LEAD_BRIDGE_CRM_NAME, $port, null, $flags ) ) {
			throw new \RuntimeException( 'CRM unreachable: ' . mysqli_connect_error() );
		}
		$db->set_charset( 'utf8mb4' );
		$this->db = $db;
	}

	/**
	 * @param array<string,string> $row
	 * @return int the new inquiry id
	 */
	public function insert( array $row ): int {
		$row     = $this->only_known_columns( $row );
		$columns = array_keys( $row );
		$sql     = sprintf(
			'INSERT INTO `%s` (`%s`) VALUES (%s)',
			self::TABLE,
			implode( '`, `', $columns ),
			implode( ', ', array_fill( 0, count( $columns ), '?' ) )
		);
		$this->run( $sql, array_values( $row ) );
		return (int) $this->db->insert_id;
	}

	/** @param array<string,string> $row */
	public function update( int $id, array $row ): void {
		$row  = $this->only_known_columns( $row );
		$sets = implode( ', ', array_map( static fn( string $c ): string => "`{$c}` = ?", array_keys( $row ) ) );
		$stmt = $this->run( sprintf( 'UPDATE `%s` SET %s WHERE id = ?', self::TABLE, $sets ), array_merge( array_values( $row ), array( $id ) ), 'i' );
		// affected_rows is 0 both when nothing changed and when the row is gone.
		// Tell them apart, so a deleted CRM record is reported and not ignored.
		if ( 0 === $stmt->affected_rows ) {
			$check = $this->run( sprintf( 'SELECT id FROM `%s` WHERE id = ?', self::TABLE ), array( $id ), 'i', true );
			$check->store_result();
			if ( 0 === $check->num_rows ) {
				throw new \RuntimeException( "CRM inquiry {$id} no longer exists." );
			}
		}
	}

	/**
	 * @param array<int,mixed> $values
	 * @throws \RuntimeException
	 */
	private function run( string $sql, array $values, string $last_type = '', bool $only_last = false ): \mysqli_stmt {
		$stmt = $this->db->prepare( $sql );
		if ( false === $stmt ) {
			throw new \RuntimeException( 'CRM rejected the statement: ' . $this->db->error );
		}
		$types = $only_last ? $last_type : str_repeat( 's', count( $values ) - strlen( $last_type ) ) . $last_type;
		$stmt->bind_param( $types, ...$values );
		if ( ! $stmt->execute() ) {
			throw new \RuntimeException( 'CRM write failed: ' . $stmt->error );
		}
		return $stmt;
	}

	/**
	 * @param array<string,string> $row
	 * @return array<string,string>
	 */
	private function only_known_columns( array $row ): array {
		return array_intersect_key( $row, array_flip( self::COLUMNS ) );
	}

	public function close(): void {
		$this->db->close();
	}
}
