<?php
/**
 * wp eval-file make-pages.php <pages.txt>
 * Creates one published page per path in the file, with parents as needed.
 */
$paths = array_filter( array_map( 'trim', file( $args[0] ) ) );
$made  = 0;
foreach ( $paths as $path ) {
	$parent = 0;
	foreach ( explode( '/', trim( $path, '/' ) ) as $slug ) {
		$existing = get_posts( array( 'post_type' => 'page', 'name' => $slug, 'post_parent' => $parent, 'post_status' => 'publish', 'numberposts' => 1, 'fields' => 'ids' ) );
		if ( $existing ) {
			$parent = (int) $existing[0];
			continue;
		}
		$parent = (int) wp_insert_post( array( 'post_type' => 'page', 'post_status' => 'publish', 'post_title' => ucwords( str_replace( '-', ' ', $slug ) ), 'post_name' => $slug, 'post_parent' => $parent, 'post_content' => 'Page.' ) );
		++$made;
	}
}
echo "created {$made} pages\n";
