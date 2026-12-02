<?php
/**
 * Router for PHP's built-in web server, used only by the tests.
 *
 * It does what the standard WordPress rewrite rules do on Apache or Nginx:
 * real files are served as they are, and every other address (including old
 * ".html" URLs) is handed to WordPress, so redirects for them can fire.
 */
$root = $_SERVER['DOCUMENT_ROOT'];
$path = urldecode( (string) parse_url( $_SERVER['REQUEST_URI'], PHP_URL_PATH ) );
if ( '/' !== $path && file_exists( $root . $path ) ) {
	return false;
}
$_SERVER['SCRIPT_NAME']     = '/index.php';
$_SERVER['PHP_SELF']        = '/index.php';
$_SERVER['SCRIPT_FILENAME'] = $root . '/index.php';
chdir( $root );
require $root . '/index.php';
