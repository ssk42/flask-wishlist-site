#!/usr/bin/env python3
"""Optional macOS-only native diagnostic; not an XCTest or release gate."""
import argparse
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

TOOLS = Path(__file__).resolve().parent
IOS = TOOLS.parents[1]
EXCLUDED_SOURCE = 'PushPermissionPolicy.swift'
EXCLUDED_TEST = 'PushPermissionPolicyTests.swift'
METHOD = re.compile(r'^\s*func (test\w+)\(\)\s*(async)?\s*(throws)?\s*\{', re.M)
TEST_DECLARATION = re.compile(r'\bfunc test\w+\s*\(')
CLASS = re.compile(r'final class (\w+): XCTestCase')
NETWORK_PROFILE = '(version 1) (allow default) (deny network*)'


def prepare_test_bodies(destination, match=None):
    source = IOS / 'WishlistKitTests'
    tests = []
    for path in sorted(source.glob('*.swift')):
        if path.name == EXCLUDED_TEST:
            continue
        text = path.read_text()
        classes = CLASS.findall(text)
        methods = METHOD.findall(text)
        if len(classes) != 1 or not methods or len(methods) != len(TEST_DECLARATION.findall(text)):
            raise RuntimeError(f'unsupported test declaration shape: {path.name}')
        if re.search(r'\b(?:setUp|setUpWithError|tearDownWithError|expectation|waitForExpectations)\s*\(', text):
            raise RuntimeError(f'unsupported XCTest lifecycle or expectation: {path.name}')
        # Today's tests use an in-memory token store and a URLProtocol fixture.
        # Refuse explicit persistent-keychain or shared live-client test calls.
        if re.search(r'\b(KeychainTokenStore\s*\(|IntentService\.shared\b|URLSession\.shared\b)', text):
            raise RuntimeError(f'nonisolated fixture access in {path.name}')
        if text.count('import XCTest') != 1:
            raise RuntimeError(f'unexpected XCTest import shape: {path.name}')
        if 'override func tearDown()' in text and 'override func tearDown() { StubURLProtocol.handler = nil; super.tearDown() }' not in text:
            raise RuntimeError(f'unsupported teardown shape: {path.name}')
        klass = classes[0]
        transformed = (text.replace('import XCTest', 'import Foundation', 1)
                       .replace(': XCTestCase {', ' {', 1)
                       .replace('override func tearDown()', 'func tearDown()')
                       .replace('; super.tearDown()', ''))
        (destination / path.name).write_text(transformed)
        for method, async_, throws in methods:
            name = f'{klass}.{method}'
            if not match or match in name:
                tests.append((klass, method, bool(async_), bool(throws), 'func tearDown()' in transformed))
    if not tests:
        raise RuntimeError('no portable test bodies selected')
    if not (source / EXCLUDED_TEST).is_file():
        raise RuntimeError('iOS-only exclusion changed; review the diagnostic coverage')
    shutil.copyfile(source / 'Support' / 'StubURLProtocol.swift', destination / 'StubURLProtocol.swift')
    shutil.copyfile(TOOLS / 'Assertions.swift', destination / 'Assertions.swift')
    return tests


def write_runner(destination, tests):
    lines = ['import Foundation', '@main struct RunPortableDiagnostics {',
             '    @MainActor static func main() async {', '        var passed = 0; var total = 0']
    for klass, method, async_, throws, teardown in tests:
        call = ('try ' if throws else '') + ('await ' if async_ else '') + f'test.{method}()'
        lines.extend(['        do {', '            let start = DiagnosticRecorder.shared.failures',
                      f'            let test = {klass}()', '            StubURLProtocol.handler = nil'])
        if throws:
            lines.append(f'            do {{ {call} }} catch {{ XCTFail("unexpected throw in {klass}.{method}: \\(error)") }}')
        else:
            lines.append(f'            {call}')
        if teardown:
            lines.append('            test.tearDown()')
        lines.extend(['            StubURLProtocol.handler = nil', '            total += 1',
                      f'            if DiagnosticRecorder.shared.failures == start {{ passed += 1; print("PASS {klass}.{method}") }}',
                      '        }'])
    lines.extend(['        print("Portable diagnostic bodies: \\(passed)/\\(total) passed")',
                  '        if passed != total { Foundation.exit(1) }', '    }', '}'])
    (destination / 'RunPortableDiagnostics.swift').write_text('\n'.join(lines) + '\n')


def native_prefix():
    # An Intel Python running under Rosetta otherwise launches xcrun in the
    # wrong architecture on Apple Silicon's arm64-only Command Line Tools.
    if platform.machine() != 'x86_64':
        return []
    translated = subprocess.run(['/usr/sbin/sysctl', '-n', 'sysctl.proc_translated'],
                                capture_output=True, text=True, timeout=5)
    return ['/usr/bin/arch', '-arm64'] if translated.returncode == 0 and translated.stdout.strip() == '1' else []


def verify_adapter(swift, root, cache, prefix, env):
    """Prove expected failing assertions increment the diagnostic count."""
    source = root / 'AdapterSelfCheck.swift'
    source.write_text('''import Foundation
@main struct AdapterSelfCheck {
    static func main() throws {
        let initial = DiagnosticRecorder.shared.failures
        XCTAssertEqual(1, 2); XCTAssertTrue(false); XCTAssertFalse(true)
        XCTAssertNil(Optional(1)); XCTAssertNotNil(Optional<Int>.none)
        do { _ = try XCTUnwrap(Optional<Int>.none) } catch is DiagnosticUnwrapError {}
        if DiagnosticRecorder.shared.failures != initial + 6 { Foundation.exit(1) }
        XCTAssertEqual(3, 3); XCTAssertTrue(true); XCTAssertFalse(false)
        XCTAssertNil(Optional<Int>.none); XCTAssertNotNil(Optional(1))
        let unwrapped = try XCTUnwrap(Optional(1))
        if unwrapped != 1 || DiagnosticRecorder.shared.failures != initial + 6 { Foundation.exit(1) }
    }
}
''')
    binary = root / 'adapter-self-check'
    subprocess.run([*prefix, swift, '-swift-version', '5', '-module-cache-path', str(cache),
                    str(TOOLS / 'Assertions.swift'), str(source), '-o', str(binary)], check=True, timeout=120)
    subprocess.run([*prefix, '/usr/bin/sandbox-exec', '-p', NETWORK_PROFILE, str(binary)],
                   env=env, stdout=subprocess.DEVNULL, check=True, timeout=15)
    print('Diagnostic assertion adapter self-check passed.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--filter', help='optional substring of Class.testMethod for focused diagnostics')
    parser.add_argument('--list', action='store_true', help='list selected bodies without compiling')
    args = parser.parse_args()
    if platform.system() != 'Darwin' or not shutil.which('swiftc') or not Path('/usr/bin/sandbox-exec').is_file():
        parser.exit(1, 'Portable diagnostics require macOS, Swift, and sandbox-exec for a network-denied run.\n')
    print('PORTABLE DIAGNOSTIC ONLY — NOT XCTest, iOS simulator, app build, or release approval.', flush=True)
    print(f'Excludes the iOS-only {EXCLUDED_TEST} and {EXCLUDED_SOURCE}.', flush=True)
    with tempfile.TemporaryDirectory(prefix='wishlist-portable-diagnostics-') as temporary:
        root = Path(temporary)
        tests_dir = root / 'tests'; tests_dir.mkdir()
        try:
            tests = prepare_test_bodies(tests_dir, args.filter)
        except RuntimeError as exc:
            parser.exit(1, f'Portable diagnostic unavailable: {exc}\n')
        if args.list:
            for klass, method, *_ in tests:
                print(f'{klass}.{method}')
            print(f'{len(tests)} portable bodies selected.')
            return
        write_runner(tests_dir, tests)
        module = root / 'module'; module.mkdir()
        cache = root / 'module-cache'
        library = module / 'libWishlistKit.dylib'
        sources = sorted(path for path in (IOS / 'WishlistKit').rglob('*.swift') if path.name != EXCLUDED_SOURCE)
        swift = shutil.which('swiftc')
        prefix = native_prefix()
        env = {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': str(root), 'TMPDIR': str(root)}
        verify_adapter(swift, root, cache, prefix, env)
        subprocess.run([*prefix, swift, '-swift-version', '6', '-emit-module', '-emit-library', '-module-name', 'WishlistKit',
                        '-enable-testing', '-module-cache-path', str(cache), '-emit-module-path', str(module / 'WishlistKit.swiftmodule'),
                        '-o', str(library), *map(str, sources)], check=True, timeout=240)
        binary = root / 'diagnostic'
        # Test adapter uses Swift 5 compatibility mode; production code above is Swift 6.
        subprocess.run([*prefix, swift, '-swift-version', '5', '-module-cache-path', str(cache), '-I', str(module), '-L', str(module),
                        '-lWishlistKit', '-Xlinker', '-rpath', '-Xlinker', str(module), '-o', str(binary),
                        *map(str, sorted(tests_dir.glob('*.swift')))], check=True, timeout=240)
        # No inherited account credentials, no production network, no source-tree writes.
        subprocess.run([*prefix, '/usr/bin/sandbox-exec', '-p', NETWORK_PROFILE, str(binary)], env=env, check=True, timeout=120)
        print('Diagnostic complete. Still require the real WishlistKit XCTest and Wishlist app build gate.', flush=True)


if __name__ == '__main__':
    main()
