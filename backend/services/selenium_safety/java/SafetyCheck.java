import com.sun.source.tree.AnnotationTree;
import com.sun.source.tree.CompilationUnitTree;
import com.sun.source.tree.IdentifierTree;
import com.sun.source.tree.ImportTree;
import com.sun.source.tree.LineMap;
import com.sun.source.tree.MemberReferenceTree;
import com.sun.source.tree.MemberSelectTree;
import com.sun.source.tree.ModifiersTree;
import com.sun.source.tree.Tree;
import com.sun.source.util.JavacTask;
import com.sun.source.util.SourcePositions;
import com.sun.source.util.TreePathScanner;
import com.sun.source.util.Trees;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.PrintStream;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import javax.lang.model.element.Modifier;
import javax.tools.Diagnostic;
import javax.tools.DiagnosticCollector;
import javax.tools.JavaCompiler;
import javax.tools.JavaFileObject;
import javax.tools.SimpleJavaFileObject;
import javax.tools.ToolProvider;

/**
 * Safety rules for Selenium Java scripts (spec 0029).
 *
 * Reads one script on standard input, parses it with the JDK's own javac tree
 * API, and never compiles or runs it. Prints the violations as JSON. Only an
 * allow-list of imports is accepted; reflection, processes, threads, files,
 * the network, fully qualified names, and building or configuring a browser
 * are refused. The platform's harness supplies the browser.
 */
public final class SafetyCheck {

    /** Single type imports a script may use. */
    private static final Set<String> IMPORTS = Set.of(
        "harness.SeleniumHarness",
        "org.openqa.selenium.By",
        "org.openqa.selenium.WebDriver",
        "org.openqa.selenium.WebElement",
        "org.openqa.selenium.SearchContext",
        "org.openqa.selenium.Keys",
        "org.openqa.selenium.Alert",
        "org.openqa.selenium.Cookie",
        "org.openqa.selenium.Dimension",
        "org.openqa.selenium.Point",
        "org.openqa.selenium.Rectangle",
        "org.openqa.selenium.WindowType",
        "org.openqa.selenium.JavascriptExecutor",
        "org.openqa.selenium.WebDriverException",
        "org.openqa.selenium.TimeoutException",
        "org.openqa.selenium.NotFoundException",
        "org.openqa.selenium.NoSuchElementException",
        "org.openqa.selenium.NoSuchFrameException",
        "org.openqa.selenium.NoSuchWindowException",
        "org.openqa.selenium.NoAlertPresentException",
        "org.openqa.selenium.StaleElementReferenceException",
        "org.openqa.selenium.ElementNotInteractableException",
        "org.openqa.selenium.ElementClickInterceptedException",
        "org.openqa.selenium.InvalidElementStateException",
        "org.openqa.selenium.InvalidSelectorException",
        "org.openqa.selenium.UnhandledAlertException",
        "org.openqa.selenium.support.ui.WebDriverWait",
        "org.openqa.selenium.support.ui.FluentWait",
        "org.openqa.selenium.support.ui.Wait",
        "org.openqa.selenium.support.ui.ExpectedConditions",
        "org.openqa.selenium.support.ui.ExpectedCondition",
        "org.openqa.selenium.support.ui.Select",
        "org.openqa.selenium.interactions.Actions",
        "org.junit.jupiter.api.Test",
        "org.junit.jupiter.api.BeforeEach",
        "org.junit.jupiter.api.AfterEach",
        "org.junit.jupiter.api.BeforeAll",
        "org.junit.jupiter.api.AfterAll",
        "org.junit.jupiter.api.DisplayName",
        "org.junit.jupiter.api.Disabled",
        "org.junit.jupiter.api.Tag",
        "org.junit.jupiter.api.Order",
        "org.junit.jupiter.api.TestMethodOrder",
        "org.junit.jupiter.api.MethodOrderer",
        "org.junit.jupiter.api.Timeout",
        "org.junit.jupiter.api.Nested",
        "org.junit.jupiter.api.RepeatedTest",
        "org.junit.jupiter.api.TestInstance",
        "org.junit.jupiter.api.Assertions",
        "org.junit.jupiter.api.Assumptions",
        "org.junit.jupiter.api.extension.ExtendWith",
        "java.time.Duration",
        "java.time.Instant",
        "java.time.LocalDate",
        "java.time.LocalDateTime",
        "java.time.LocalTime",
        "java.time.format.DateTimeFormatter",
        "java.util.List",
        "java.util.ArrayList",
        "java.util.LinkedList",
        "java.util.Map",
        "java.util.HashMap",
        "java.util.LinkedHashMap",
        "java.util.TreeMap",
        "java.util.Set",
        "java.util.HashSet",
        "java.util.LinkedHashSet",
        "java.util.TreeSet",
        "java.util.Arrays",
        "java.util.Collections",
        "java.util.Iterator",
        "java.util.Locale",
        "java.util.Objects",
        "java.util.Optional",
        "java.util.Random",
        "java.util.UUID",
        "java.util.regex.Pattern",
        "java.util.regex.Matcher",
        "java.util.stream.Collectors",
        "java.util.stream.Stream",
        "java.util.stream.IntStream",
        "java.util.function.Function",
        "java.util.function.Supplier",
        "java.util.function.Predicate",
        "java.util.function.Consumer",
        "java.util.function.BiFunction"
    );

    /** Types whose static members may be imported, one by one or with `.*`. */
    private static final Set<String> STATIC_IMPORTS = Set.of(
        "org.junit.jupiter.api.Assertions",
        "org.junit.jupiter.api.Assumptions",
        "org.openqa.selenium.support.ui.ExpectedConditions"
    );

    /** First names of packages: a name that starts with one is a fully qualified name. */
    private static final Set<String> PACKAGE_ROOTS = Set.of(
        "java", "javax", "jdk", "sun", "com", "org", "net", "io", "harness", "junit", "kotlin", "scala", "groovy"
    );

    /** java.lang types, always in scope, that reach processes, threads, class loading, or the JVM. */
    private static final Set<String> BLOCKED_TYPES = Set.of(
        "Runtime", "ProcessBuilder", "Process", "ProcessHandle", "Thread", "ThreadGroup", "ThreadLocal",
        "InheritableThreadLocal", "ClassLoader", "Class", "ClassValue", "Module", "ModuleLayer", "StackWalker",
        "SecurityManager", "Compiler", "Package", "ScopedValue", "StructuredTaskScope", "StackTraceElement",
        // Selenium types that build, reach, or save outside the browser.
        "OutputType", "TakesScreenshot", "HasDevTools", "HasCdp", "HasBiDi", "HasDownloads",
        "LocalFileDetector", "FileDetector", "RemoteWebDriver", "ChromeDriver", "ChromeOptions",
        "ChromeDriverService", "DriverService", "Augmenter", "WrapsDriver"
    );

    /** Methods refused on any object: reflection, class loading, processes, and driver internals. */
    private static final Set<String> BLOCKED_METHODS = Set.of(
        "getClass", "forName", "getDeclaredMethod", "getDeclaredMethods", "getDeclaredField", "getDeclaredFields",
        "getDeclaredConstructor", "getDeclaredConstructors", "getMethod", "getMethods", "getField", "getFields",
        "getConstructor", "getConstructors", "invoke", "newInstance", "setAccessible", "getClassLoader",
        "loadClass", "exec", "load", "loadLibrary", "exit", "halt", "getRuntime", "setProperty", "getProperty",
        "getProperties", "setOut", "setErr", "setIn", "getScreenshotAs", "executeCdpCommand", "getDevTools",
        "setFileDetector", "getDownloadableFiles", "downloadFile", "deleteDownloadableFiles", "getWrappedDriver"
    );

    /** The only `System` members a script may use. */
    private static final Set<String> SYSTEM_MEMBERS = Set.of("getenv", "out", "err", "currentTimeMillis", "nanoTime", "lineSeparator");

    private static final Set<Modifier> BLOCKED_MODIFIERS = Set.of(Modifier.NATIVE);

    private record Violation(long line, long column, String rule, String message) {}

    public static void main(String[] args) throws IOException {
        String source = new String(readAll(System.in), StandardCharsets.UTF_8);
        List<Violation> violations = check(source);
        PrintStream out = new PrintStream(System.out, true, StandardCharsets.UTF_8);
        out.println(toJson(violations));
    }

    static List<Violation> check(String source) throws IOException {
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        if (compiler == null) {
            throw new IllegalStateException("javac is not available; a JDK is needed, not a JRE");
        }
        JavaFileObject file = new SimpleJavaFileObject(URI.create("string:///Script.java"), JavaFileObject.Kind.SOURCE) {
            @Override
            public CharSequence getCharContent(boolean ignoreEncodingErrors) {
                return source;
            }
        };
        DiagnosticCollector<JavaFileObject> diagnostics = new DiagnosticCollector<>();
        JavacTask task = (JavacTask) compiler.getTask(null, null, diagnostics, List.of("-proc:none"), null, List.of(file));
        List<Violation> violations = new ArrayList<>();
        Iterable<? extends CompilationUnitTree> units = task.parse();
        for (Diagnostic<? extends JavaFileObject> diagnostic : diagnostics.getDiagnostics()) {
            if (diagnostic.getKind() == Diagnostic.Kind.ERROR) {
                violations.add(new Violation(
                    Math.max(diagnostic.getLineNumber(), 0), Math.max(diagnostic.getColumnNumber(), 0), "syntax",
                    "the script does not parse: " + diagnostic.getMessage(Locale.ROOT)));
            }
        }
        if (!violations.isEmpty()) {
            return violations;
        }
        SourcePositions positions = Trees.instance(task).getSourcePositions();
        for (CompilationUnitTree unit : units) {
            new Checker(unit, positions, violations).scan(unit, null);
        }
        violations.sort((a, b) -> a.line() != b.line() ? Long.compare(a.line(), b.line()) : Long.compare(a.column(), b.column()));
        return violations;
    }

    private static final class Checker extends TreePathScanner<Void, Void> {
        private final CompilationUnitTree unit;
        private final SourcePositions positions;
        private final LineMap lines;
        private final List<Violation> violations;
        private int annotationDepth;

        Checker(CompilationUnitTree unit, SourcePositions positions, List<Violation> violations) {
            this.unit = unit;
            this.positions = positions;
            this.lines = unit.getLineMap();
            this.violations = violations;
        }

        private void refuse(Tree node, String rule, String message) {
            long start = positions.getStartPosition(unit, node);
            long line = start < 0 ? 0 : lines.getLineNumber(start);
            long column = start < 0 ? 0 : lines.getColumnNumber(start);
            violations.add(new Violation(line, column, rule, message));
        }

        @Override
        public Void visitCompilationUnit(CompilationUnitTree node, Void unused) {
            if (node.getPackageName() != null) {
                refuse(node.getPackage(), "package", "a 'package' line is not allowed");
            }
            if (node.getModule() != null) {
                refuse(node.getModule(), "module", "a module declaration is not allowed");
            }
            // Imports are checked here and not scanned, so their package names don't count as fully qualified names.
            for (ImportTree item : node.getImports()) {
                checkImport(item);
            }
            for (Tree declaration : node.getTypeDecls()) {
                scan(declaration, null);
            }
            return null;
        }

        private void checkImport(ImportTree node) {
            String name = node.getQualifiedIdentifier().toString();
            boolean wildcard = name.endsWith(".*");
            String base = wildcard ? name.substring(0, name.length() - 2) : name;
            if (node.isStatic()) {
                String type = wildcard ? base : base.substring(0, Math.max(base.lastIndexOf('.'), 0));
                String member = wildcard ? "" : base.substring(base.lastIndexOf('.') + 1);
                if (!STATIC_IMPORTS.contains(type)) {
                    refuse(node, "import", "static import of '" + name + "' is not allowed");
                } else if (BLOCKED_METHODS.contains(member)) {
                    refuse(node, "import", "'" + member + "' is not allowed");
                }
            } else if (wildcard) {
                refuse(node, "import", "'import " + name + "' is not allowed; import each type by name");
            } else if (!IMPORTS.contains(name)) {
                refuse(node, "import", "import of '" + name + "' is not allowed");
            }
        }

        @Override
        public Void visitModifiers(ModifiersTree node, Void unused) {
            for (Modifier modifier : node.getFlags()) {
                if (BLOCKED_MODIFIERS.contains(modifier)) {
                    refuse(node, "modifier", "'" + modifier + "' is not allowed");
                }
            }
            return super.visitModifiers(node, unused);
        }

        @Override
        public Void visitAnnotation(AnnotationTree node, Void unused) {
            String type = node.getAnnotationType().toString();
            if (type.equals("ExtendWith")) {
                boolean harnessOnly = node.getArguments().size() == 1
                    && node.getArguments().get(0).toString().replace(" ", "").matches("(value=)?SeleniumHarness\\.class");
                if (!harnessOnly) {
                    refuse(node, "extension", "@ExtendWith may only name SeleniumHarness.class");
                }
                // Checked above; its class literal is the one place `.class` is allowed.
                return null;
            }
            annotationDepth++;
            try {
                return super.visitAnnotation(node, unused);
            } finally {
                annotationDepth--;
            }
        }

        @Override
        public Void visitIdentifier(IdentifierTree node, Void unused) {
            String name = node.getName().toString();
            if (BLOCKED_TYPES.contains(name)) {
                refuse(node, "type", "'" + name + "' is not allowed");
            } else if (name.equals("System") && !isSystemMemberBase(node)) {
                refuse(node, "system", "'System' may only be used as System.getenv, System.out, or System.err");
            } else if (PACKAGE_ROOTS.contains(name) && getCurrentPath().getParentPath().getLeaf() instanceof MemberSelectTree) {
                refuse(node, "qualified", "fully qualified names are not allowed; import the type instead");
            }
            return null;
        }

        private boolean isSystemMemberBase(IdentifierTree node) {
            Tree parent = getCurrentPath().getParentPath().getLeaf();
            if (parent instanceof MemberSelectTree select && select.getExpression() == node) {
                return SYSTEM_MEMBERS.contains(select.getIdentifier().toString());
            }
            if (parent instanceof MemberReferenceTree reference && reference.getQualifierExpression() == node) {
                return SYSTEM_MEMBERS.contains(reference.getName().toString());
            }
            return false;
        }

        @Override
        public Void visitMemberSelect(MemberSelectTree node, Void unused) {
            String name = node.getIdentifier().toString();
            if (name.equals("class")) {
                refuse(node, "reflection", "class literals are not allowed");
            } else if (BLOCKED_METHODS.contains(name)) {
                refuse(node, "method", "'" + name + "' is not allowed");
            } else if (BLOCKED_TYPES.contains(name)) {
                refuse(node, "type", "'" + name + "' is not allowed");
            }
            return super.visitMemberSelect(node, unused);
        }

        @Override
        public Void visitMemberReference(MemberReferenceTree node, Void unused) {
            String name = node.getName().toString();
            if (BLOCKED_METHODS.contains(name)) {
                refuse(node, "method", "'" + name + "' is not allowed");
            }
            return super.visitMemberReference(node, unused);
        }
    }

    private static byte[] readAll(InputStream input) throws IOException {
        ByteArrayOutputStream buffer = new ByteArrayOutputStream();
        input.transferTo(buffer);
        return buffer.toByteArray();
    }

    private static String toJson(List<Violation> violations) {
        StringBuilder json = new StringBuilder("[");
        for (int i = 0; i < violations.size(); i++) {
            Violation v = violations.get(i);
            if (i > 0) {
                json.append(',');
            }
            json.append("{\"line\":").append(v.line())
                .append(",\"column\":").append(v.column())
                .append(",\"rule\":").append(quote(v.rule()))
                .append(",\"message\":").append(quote(v.message()))
                .append('}');
        }
        return json.append(']').toString();
    }

    private static String quote(String text) {
        StringBuilder out = new StringBuilder("\"");
        for (char c : text.toCharArray()) {
            switch (c) {
                case '"' -> out.append("\\\"");
                case '\\' -> out.append("\\\\");
                case '\n' -> out.append("\\n");
                case '\r' -> out.append("\\r");
                case '\t' -> out.append("\\t");
                default -> {
                    if (c < 0x20) {
                        out.append(String.format("\\u%04x", (int) c));
                    } else {
                        out.append(c);
                    }
                }
            }
        }
        return out.append('"').toString();
    }

    private SafetyCheck() {}
}
