//go:build !darwin

package sessionmanagement

func cloneFile(source string, target string) error {
	return copyFileContents(source, target)
}
