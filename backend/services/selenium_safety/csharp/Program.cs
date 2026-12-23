// Safety rules for Selenium C# scripts (spec 0029).
//
// Reads one script on standard input, parses it with Roslyn, and never
// compiles or runs it. Prints the violations as JSON. Only an allow-list of
// namespaces may be imported; reflection, processes, files, the network,
// unsafe code, fully qualified names, and building or configuring a browser
// are refused. The platform's harness supplies the browser.

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.Json;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

internal static class Program
{
    private static int Main()
    {
        Console.InputEncoding = Encoding.UTF8;
        var source = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8).ReadToEnd();
        var violations = Rules.Check(source);
        using var output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false));
        output.Write(JsonSerializer.Serialize(violations.Select(v => new { line = v.Line, column = v.Column, rule = v.Rule, message = v.Message })));
        return 0;
    }
}

internal sealed record Violation(int Line, int Column, string Rule, string Message);

internal static class Rules
{
    // Namespaces a script may import with `using`.
    private static readonly HashSet<string> Namespaces = new(StringComparer.Ordinal)
    {
        "System", "System.Linq", "System.Collections.Generic", "System.Text", "System.Text.RegularExpressions",
        "System.Globalization", "NUnit.Framework", "OpenQA.Selenium", "OpenQA.Selenium.Support.UI",
        "OpenQA.Selenium.Interactions", "Harness",
    };

    // First names of namespaces: a dotted name that starts with one is fully qualified.
    private static readonly HashSet<string> NamespaceRoots = new(StringComparer.Ordinal)
    {
        "System", "Microsoft", "OpenQA", "NUnit", "Harness", "Internal", "Interop", "Windows", "Mono", "FxResources", "SeleniumManager",
    };

    // Names refused anywhere: reflection, processes, the runtime, and driver internals.
    private static readonly HashSet<string> BlockedNames = new(StringComparer.Ordinal)
    {
        // System types that reach reflection, loading, the process, or native code.
        "Type", "Activator", "AppDomain", "AppContext", "Assembly", "GC", "Delegate", "MulticastDelegate",
        "RuntimeTypeHandle", "RuntimeMethodHandle", "TypedReference", "ArgIterator", "IntPtr", "UIntPtr",
        // Reflection and invocation members.
        "GetType", "GetMethod", "GetMethods", "GetField", "GetFields", "GetProperty", "GetProperties", "GetMember",
        "GetMembers", "GetConstructor", "GetConstructors", "InvokeMember", "CreateInstance", "CreateDelegate",
        "DynamicInvoke", "MakeGenericType", "MakeGenericMethod", "GetTypeFromHandle", "GetTypeFromProgID",
        "GetTypeFromCLSID", "Load", "LoadFrom", "LoadFile", "UnsafeLoadFrom",
        // Selenium: building, configuring, or saving outside the browser.
        "ChromeDriver", "ChromeOptions", "ChromeDriverService", "DriverService", "DriverOptions", "RemoteWebDriver",
        "WebDriver", "DriverFinder", "SeleniumManager", "Proxy", "Screenshot", "ITakesScreenshot", "GetScreenshot",
        "SaveAsFile", "PrintDocument", "ICommandExecutor", "CommandExecutor", "DriverCommand", "INetwork", "Network",
        "IDevTools", "GetDevToolsSession", "DevToolsSession", "LocalFileDetector", "FileDetector", "IFileDetector",
        "IAllowsFileDetection", "IHasDownloads", "DownloadFile", "GetDownloadableFiles", "DeleteDownloadableFiles",
        "IWrapsDriver", "WrappedDriver", "ICustomDriverCommandExecutor", "ExecuteCustomDriverCommand",
        // NUnit: copies files into the results.
        "AddTestAttachment",
    };

    // The only members of `Environment` a script may use.
    private static readonly HashSet<string> EnvironmentMembers = new(StringComparer.Ordinal) { "GetEnvironmentVariable", "NewLine" };

    public static List<Violation> Check(string source)
    {
        var options = new CSharpParseOptions(LanguageVersion.CSharp12, DocumentationMode.None, SourceCodeKind.Regular);
        var tree = CSharpSyntaxTree.ParseText(source, options);
        var violations = new List<Violation>();
        foreach (var diagnostic in tree.GetDiagnostics().Where(d => d.Severity == DiagnosticSeverity.Error))
        {
            var position = diagnostic.Location.GetLineSpan().StartLinePosition;
            violations.Add(new Violation(position.Line + 1, position.Character + 1, "syntax", "the script does not parse: " + diagnostic.GetMessage()));
        }
        if (violations.Count > 0)
        {
            return violations;
        }
        var walker = new Walker(violations);
        walker.Visit(tree.GetRoot());
        return violations.OrderBy(v => v.Line).ThenBy(v => v.Column).ToList();
    }

    private sealed class Walker : CSharpSyntaxWalker
    {
        private readonly List<Violation> _violations;

        public Walker(List<Violation> violations) : base(SyntaxWalkerDepth.StructuredTrivia)
        {
            _violations = violations;
        }

        private void Refuse(SyntaxNode node, string rule, string message) => Refuse(node.GetLocation(), rule, message);

        private void Refuse(SyntaxToken token, string rule, string message) => Refuse(token.GetLocation(), rule, message);

        private void Refuse(Location location, string rule, string message)
        {
            var position = location.GetLineSpan().StartLinePosition;
            _violations.Add(new Violation(position.Line + 1, position.Character + 1, rule, message));
        }

        public override void VisitUsingDirective(UsingDirectiveSyntax node)
        {
            var name = node.Name?.ToString().Replace(" ", "") ?? node.NamespaceOrType.ToString();
            if (node.GlobalKeyword.IsKind(SyntaxKind.GlobalKeyword))
            {
                Refuse(node, "using", "'global using' is not allowed");
            }
            else if (node.StaticKeyword.IsKind(SyntaxKind.StaticKeyword))
            {
                Refuse(node, "using", $"'using static {name}' is not allowed");
            }
            else if (node.Alias != null)
            {
                Refuse(node, "using", "using aliases are not allowed");
            }
            else if (!Namespaces.Contains(name))
            {
                Refuse(node, "using", $"'using {name}' is not allowed");
            }
            // Not scanned further: its namespace name is not a fully qualified use.
        }

        public override void VisitExternAliasDirective(ExternAliasDirectiveSyntax node) => Refuse(node, "using", "'extern alias' is not allowed");

        public override void VisitNamespaceDeclaration(NamespaceDeclarationSyntax node)
        {
            CheckNamespace(node.Name);
            foreach (var member in node.Usings) Visit(member);
            foreach (var member in node.Members) Visit(member);
        }

        public override void VisitFileScopedNamespaceDeclaration(FileScopedNamespaceDeclarationSyntax node)
        {
            CheckNamespace(node.Name);
            foreach (var member in node.Usings) Visit(member);
            foreach (var member in node.Members) Visit(member);
        }

        // Inside `namespace System { }`, `IO.File` would resolve; only a plain name of the script's own is allowed.
        private void CheckNamespace(NameSyntax name)
        {
            if (name is not IdentifierNameSyntax identifier || NamespaceRoots.Contains(identifier.Identifier.ValueText))
            {
                Refuse(name, "namespace", $"namespace '{name}' is not allowed; use 'namespace GeneratedTests;' or none");
            }
        }

        public override void VisitQualifiedName(QualifiedNameSyntax node)
        {
            if (LeftmostName(node) is { } root && NamespaceRoots.Contains(root))
            {
                Refuse(node, "qualified", "fully qualified names are not allowed; add an allowed using directive instead");
                return;
            }
            base.VisitQualifiedName(node);
        }

        public override void VisitAliasQualifiedName(AliasQualifiedNameSyntax node) => Refuse(node, "qualified", "'global::' names are not allowed");

        public override void VisitMemberAccessExpression(MemberAccessExpressionSyntax node)
        {
            if (node.Expression is IdentifierNameSyntax root)
            {
                var text = root.Identifier.ValueText;
                if (NamespaceRoots.Contains(text))
                {
                    Refuse(node, "qualified", "fully qualified names are not allowed; add an allowed using directive instead");
                    return;
                }
                if (text == "Environment")
                {
                    if (!EnvironmentMembers.Contains(node.Name.Identifier.ValueText))
                    {
                        Refuse(node, "environment", $"'Environment.{node.Name.Identifier.ValueText}' is not allowed");
                    }
                    Visit(node.Name);
                    return;
                }
            }
            base.VisitMemberAccessExpression(node);
        }

        public override void VisitIdentifierName(IdentifierNameSyntax node)
        {
            var text = node.Identifier.ValueText;
            if (BlockedNames.Contains(text))
            {
                Refuse(node, "name", $"'{text}' is not allowed");
            }
            else if (text == "Environment")
            {
                // Reached only when not the left side of an allowed `Environment.X`.
                Refuse(node, "environment", "'Environment' may only be used as Environment.GetEnvironmentVariable");
            }
            else if (text == "dynamic")
            {
                Refuse(node, "dynamic", "'dynamic' is not allowed");
            }
        }

        public override void VisitGenericName(GenericNameSyntax node)
        {
            if (BlockedNames.Contains(node.Identifier.ValueText))
            {
                Refuse(node, "name", $"'{node.Identifier.ValueText}' is not allowed");
            }
            base.VisitGenericName(node);
        }

        public override void VisitTypeOfExpression(TypeOfExpressionSyntax node) => Refuse(node, "reflection", "'typeof' is not allowed");

        public override void VisitPointerType(PointerTypeSyntax node) => Refuse(node, "unsafe", "pointer types are not allowed");

        public override void VisitFunctionPointerType(FunctionPointerTypeSyntax node) => Refuse(node, "unsafe", "function pointers are not allowed");

        public override void VisitFixedStatement(FixedStatementSyntax node) => Refuse(node, "unsafe", "'fixed' is not allowed");

        public override void VisitUnsafeStatement(UnsafeStatementSyntax node) => Refuse(node, "unsafe", "'unsafe' is not allowed");

        public override void VisitStackAllocArrayCreationExpression(StackAllocArrayCreationExpressionSyntax node) => Refuse(node, "unsafe", "'stackalloc' is not allowed");

        public override void VisitImplicitStackAllocArrayCreationExpression(ImplicitStackAllocArrayCreationExpressionSyntax node) => Refuse(node, "unsafe", "'stackalloc' is not allowed");

        public override void VisitMakeRefExpression(MakeRefExpressionSyntax node) => Refuse(node, "unsafe", "'__makeref' is not allowed");

        public override void VisitRefTypeExpression(RefTypeExpressionSyntax node) => Refuse(node, "unsafe", "'__reftype' is not allowed");

        public override void VisitRefValueExpression(RefValueExpressionSyntax node) => Refuse(node, "unsafe", "'__refvalue' is not allowed");

        public override void VisitToken(SyntaxToken token)
        {
            if (token.IsKind(SyntaxKind.UnsafeKeyword) || token.IsKind(SyntaxKind.ExternKeyword))
            {
                Refuse(token, "unsafe", $"'{token.ValueText}' is not allowed");
            }
            else if (token.IsKind(SyntaxKind.ArgListKeyword))
            {
                Refuse(token, "unsafe", "'__arglist' is not allowed");
            }
            base.VisitToken(token);
        }

        public override void VisitReferenceDirectiveTrivia(ReferenceDirectiveTriviaSyntax node) => Refuse(node, "directive", "'#r' is not allowed");

        public override void VisitLoadDirectiveTrivia(LoadDirectiveTriviaSyntax node) => Refuse(node, "directive", "'#load' is not allowed");

        private static string? LeftmostName(NameSyntax name) => name switch
        {
            QualifiedNameSyntax qualified => LeftmostName(qualified.Left),
            IdentifierNameSyntax identifier => identifier.Identifier.ValueText,
            AliasQualifiedNameSyntax => "global",
            _ => null,
        };
    }
}
