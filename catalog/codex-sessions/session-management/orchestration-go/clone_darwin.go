//go:build darwin

package sessionmanagement

import "golang.org/x/sys/unix"

// cloneFile makes target an independent copy of source. A copy-on-write clone
// shares no later writes with the source; it falls back to a byte copy where
// the filesystem cannot clone.
func cloneFile(source string, target string) error {
	if err := unix.Clonefile(source, target, unix.CLONE_NOFOLLOW); err == nil {
		return nil
	}
	return copyFileContents(source, target)
}
