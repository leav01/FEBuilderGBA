// Build with the SDK's Roslyn assemblies using EntryRoutes.csproj.
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Xml.Linq;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

var root = args[0];
var games = new[]{"FE6J","FE7J","FE7U","FE8J","FE8U"};
string Csv(string s) => "\"" + s.Replace("\"", "\"\"") + "\"";

bool? Match(ExpressionSyntax test, string game)
{
    if (test is ParenthesizedExpressionSyntax group) return Match(group.Expression,game);
    if (test is PrefixUnaryExpressionSyntax prefix && prefix.IsKind(SyntaxKind.LogicalNotExpression))
        return !Match(prefix.Operand,game);
    if (test is BinaryExpressionSyntax b)
    {
        bool? left=Match(b.Left,game), right=Match(b.Right,game);
        if (b.IsKind(SyntaxKind.LogicalAndExpression)) return left & right;
        if (b.IsKind(SyntaxKind.LogicalOrExpression)) return left | right;
        if (b.IsKind(SyntaxKind.EqualsExpression) || b.IsKind(SyntaxKind.NotEqualsExpression))
        {
            var a=b.Left.ToString();
            var c=b.Right.ToString();
            bool? eq=null;
            if (a=="Program.ROM.RomInfo.version" && (c=="6" || c=="7" || c=="8")) eq=(c==game.Substring(2,1));
            else if (left.HasValue && right.HasValue) eq=left.Value==right.Value;
            return b.IsKind(SyntaxKind.EqualsExpression) ? eq : !eq;
        }
    }
    if (test.ToString()=="Program.ROM.RomInfo.is_multibyte") return game.EndsWith("J");
    if (test.IsKind(SyntaxKind.TrueLiteralExpression)) return true;
    if (test.IsKind(SyntaxKind.FalseLiteralExpression)) return false;
    return null;
}

string Region(string form, string game, List<Tuple<ExpressionSyntax,bool>> branches)
{
    if (form.StartsWith("MainFE") && form.Substring(6,1)!=game.Substring(2,1)) return "other main window";
    bool conditional=false;
    foreach(var branch in branches)
    {
        bool? match=Match(branch.Item1,game);
        if (!match.HasValue) conditional=true;
        else if (match.Value!=branch.Item2) return "excluded by branch";
    }
    return conditional ? "conditional" : "candidate";
}

var lines=new List<string>{"form,control,event,handler,source_line,call,target,enclosing_conditions,"+String.Join(",",games)};
var forms=new[]{"MainFE6Form","MainFE7Form","MainFE8Form","MainSimpleMenuForm","MainSimpleMenuImageSubForm"};
foreach(string form in forms)
{
    var tree=CSharpSyntaxTree.ParseText(File.ReadAllText(Path.Combine(root,"FEBuilderGBA",form+".cs")),
        new CSharpParseOptions(preprocessorSymbols:new[]{"DEBUG","TRACE"}));
    var methods=tree.GetRoot().DescendantNodes().OfType<MethodDeclarationSyntax>()
        .ToLookup(m=>m.Identifier.ValueText);
    var bindings=File.ReadLines(Path.Combine(root,"tests","linear64","form-events.csv")).Skip(1)
        .Select(line=>line.Split(',')).Where(fields=>fields[0]==form+".Designer.cs");
    foreach(var binding in bindings)
    {
        string handler=binding[4];
        var entries=new List<Tuple<SyntaxNode,string,string>>();
        foreach(var method in methods[handler])
        {
            foreach(var call in method.DescendantNodes().OfType<InvocationExpressionSyntax>())
            {
                var member=call.Expression as MemberAccessExpressionSyntax;
                var generic=(member==null ? call.Expression : member.Name) as GenericNameSyntax;
                if (generic!=null && (generic.Identifier.ValueText=="JumpForm" || generic.Identifier.ValueText=="JumpFormLow"))
                    entries.Add(Tuple.Create((SyntaxNode)call,generic.Identifier.ValueText,generic.TypeArgumentList.Arguments.ToString()));
                else if (member!=null && (member.Expression.ToString()=="MainFormUtil" ||
                    member.Name.Identifier.ValueText=="PerformClick" || member.Name.Identifier.ValueText=="ShowDialog"))
                    entries.Add(Tuple.Create((SyntaxNode)call,"call",member.ToString()));
            }
            if (entries.Count==0) entries.Add(Tuple.Create((SyntaxNode)method,"handler",handler));
        }
        if (entries.Count==0) throw new InvalidDataException("Missing handler "+form+"."+handler);
        foreach(var entry in entries)
        {
            var branches=new List<Tuple<ExpressionSyntax,bool>>();
            foreach(var cond in entry.Item1.Ancestors().OfType<IfStatementSyntax>().Reverse())
                branches.Add(Tuple.Create(cond.Condition,cond.Statement.Span.Contains(entry.Item1.Span)));
            var row=new[]{form,binding[2],binding[3],handler,
                (tree.GetLineSpan(entry.Item1.Span).StartLinePosition.Line+1).ToString(),entry.Item2,entry.Item3,
                String.Join(" && ",branches.Select(b=>(b.Item2?"":"!")+"("+b.Item1.ToString().Replace("\r"," ").Replace("\n"," ")+")"))}
                .Concat(games.Select(g=>Region(form,g,branches)));
            lines.Add(String.Join(",",row.Select(Csv)));
        }
    }
}
File.WriteAllText(args[1],String.Join("\n",lines)+"\n",new System.Text.UTF8Encoding(false));

// Designer event tables miss the runtime registration of labels, context menus,
// keyboard actions and drag targets. Keep each actual call site source-addressable.
var projectDir=Path.Combine(root,"FEBuilderGBA");
var included=XDocument.Load(Path.Combine(projectDir,"FEBuilderGBA.csproj")).Descendants()
    .Where(e=>e.Name.LocalName=="Compile").Select(e=>(string)e.Attribute("Include"))
    .Where(p=>p!=null && !p.EndsWith(".Designer.cs",StringComparison.OrdinalIgnoreCase))
    .OrderBy(p=>p,StringComparer.Ordinal);
var events=new HashSet<string>(File.ReadLines(Path.Combine(root,"tests","linear64","form-events.csv"))
    .Skip(1).Select(l=>l.Split(',')[3]),StringComparer.Ordinal);
events.UnionWith(new[]{"DragEnter","DragOver","DragDrop","Opening","ItemClicked","DropDownOpening",
    "MouseWheel","PostAddressListExpandsEvent","PostWriteHandler"});
var helpers=new HashSet<string>{"AllowDropFilename","MakeGeneralAddressListContextMenu","MakeEditListboxContextMenuN"};
var hooks=new List<string>{"source,line,owner,method,receiver,event_or_helper,handler_or_arguments,conditions"};
string Inline(SyntaxNode n)=>String.Join(" ",n.ToString().Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries)
    .Select(s=>s.Trim()));
foreach(string file in included)
{
    var tree=CSharpSyntaxTree.ParseText(File.ReadAllText(Path.Combine(projectDir,file)),
        new CSharpParseOptions(preprocessorSymbols:new[]{"DEBUG","TRACE"}));
    foreach(var node in tree.GetRoot().DescendantNodes())
    {
        string receiver, kind, handling;
        if(node is AssignmentExpressionSyntax assign && assign.IsKind(SyntaxKind.AddAssignmentExpression)
            && assign.Left is MemberAccessExpressionSyntax member && events.Contains(member.Name.Identifier.ValueText))
        {
            receiver=Inline(member.Expression);
            kind=member.Name.Identifier.ValueText;
            handling=assign.Right is AnonymousFunctionExpressionSyntax ? "inline callback" : Inline(assign.Right);
        }
        else if(node is InvocationExpressionSyntax invoke && invoke.Expression is MemberAccessExpressionSyntax factory
            && helpers.Contains(factory.Name.Identifier.ValueText))
        {
            receiver=Inline(factory.Expression);
            kind=factory.Name.Identifier.ValueText;
            handling=String.Join(", ",invoke.ArgumentList.Arguments.Select(a=>a.Expression is AnonymousFunctionExpressionSyntax
                ? "inline callback" : Inline(a)));
        }
        else continue;
        var container=node.Ancestors().OfType<BaseTypeDeclarationSyntax>().FirstOrDefault();
        var method=node.Ancestors().OfType<BaseMethodDeclarationSyntax>().FirstOrDefault();
        string methodName=method is ConstructorDeclarationSyntax ctor ? ctor.Identifier.ValueText :
            method is MethodDeclarationSyntax decl ? decl.Identifier.ValueText : "";
        var guards=node.Ancestors().OfType<IfStatementSyntax>().Reverse().Select(cond=>
            (cond.Statement.Span.Contains(node.Span)?"":"!")+"("+Inline(cond.Condition)+")");
        hooks.Add(String.Join(",",new[]{file.Replace('\\','/'),(tree.GetLineSpan(node.Span).StartLinePosition.Line+1).ToString(),
            container?.Identifier.ValueText??"",methodName,receiver,kind,handling,String.Join(" && ",guards)}.Select(Csv)));
    }
}
File.WriteAllText(args[2],String.Join("\n",hooks)+"\n",new System.Text.UTF8Encoding(false));
