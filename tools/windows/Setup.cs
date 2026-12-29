using System;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Collections.Generic;
using System.Globalization;
using System.Diagnostics;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Markup;
using System.Xml.Linq;
using Microsoft.Win32;

[assembly: AssemblyProduct("AxolBeam")]
[assembly: AssemblyFileVersion("0.1.0.3")]
[assembly: AssemblyInformationalVersion("0.1.0.3")]
class Setup {
 const string Name="AxolBeam";
 const string Reg=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\AxolBeam";
 static string Folder(Environment.SpecialFolder f){return Environment.GetFolderPath(f);}
 static string Root=Path.Combine(Folder(Environment.SpecialFolder.LocalApplicationData),"Programs","AxolBeam");
 static string Desktop=Folder(Environment.SpecialFolder.DesktopDirectory), Menu=Folder(Environment.SpecialFolder.Programs);
 static string Language=CultureInfo.CurrentUICulture.TwoLetterISOLanguageName=="de"?"de":"en";
 static Stream Resource(string n){return Assembly.GetExecutingAssembly().GetManifestResourceStream(n);}
 static XElement Texts=XElement.Load(Resource("texts"));
 static string T(string id){return Texts.Element(Language).Element(id).Value;}
 static string Hash(Stream s){using(var h=SHA256.Create())return BitConverter.ToString(h.ComputeHash(s)).Replace("-","");}
 static string HashFile(string p){using(var f=File.OpenRead(p))return Hash(f);}
 static string FileAt(string root,string relative){
  var full=Path.GetFullPath(Path.Combine(root,relative));
  if(!full.StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase)||relative.Contains(":"))throw new InvalidDataException();
  for(string dir=Path.GetDirectoryName(full);dir!=null;dir=Path.GetDirectoryName(dir)){
   if(Directory.Exists(dir)&&(File.GetAttributes(dir)&FileAttributes.ReparsePoint)!=0)throw new IOException();
   if(dir==root)break;
  }
  return full;
 }
 static string Link(string dir){if(String.IsNullOrEmpty(dir))throw new IOException();return Path.Combine(dir,Name+".lnk");}
 static void Shortcut(string dir,bool create){
  string path=Link(dir);
  if(!create&&!File.Exists(path))return;
  dynamic ws=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
  string exe=Path.Combine(Root,"AxolBeam.exe");
  if(create){
   string temp=Path.Combine(dir,Guid.NewGuid()+".lnk");
   dynamic l=ws.CreateShortcut(temp);
   l.TargetPath=exe;l.WorkingDirectory=Root;l.IconLocation=exe+",0";
   try{l.Save();File.Move(temp,path);}finally{File.Delete(temp);}
  }else if(String.Equals((string)ws.CreateShortcut(path).TargetPath,exe,StringComparison.OrdinalIgnoreCase))File.Delete(path);
 }
 static void Clean(string dir){
  var parents=new HashSet<string>();
  using(var reader=new StreamReader(Resource("files"))){
   string line;
   while((line=reader.ReadLine())!=null){
    string p=FileAt(dir,line.Substring(65));
    if(File.Exists(p)&&HashFile(p)==line.Substring(0,64))File.Delete(p);
    for(string d=Path.GetDirectoryName(p);d!=dir;d=Path.GetDirectoryName(d))parents.Add(d);
   }
  }
  var list=new List<string>(parents);list.Sort((a,b)=>b.Length.CompareTo(a.Length));
  foreach(var d in list){
   var cache=Path.Combine(d,"__pycache__");
   if(Directory.Exists(cache)&&(File.GetAttributes(cache)&FileAttributes.ReparsePoint)==0)Empty(cache);
   Empty(d);
  }
 }
 static void Empty(string d){if(Directory.Exists(d)&&Directory.GetFileSystemEntries(d).Length==0)Directory.Delete(d);}
 static string UndoPath(){return Path.Combine(Root,"Uninstall.exe");}
 static void Remove(){
  Clean(Root);
  Shortcut(Menu,false);Shortcut(Desktop,false);
  if(File.Exists(UndoPath())&&HashFile(UndoPath())==HashFile(Assembly.GetExecutingAssembly().Location))File.Delete(UndoPath());
  Empty(Root);
  Registry.CurrentUser.DeleteSubKey(Reg,false);
 }
#if REMOVE
 [STAThread] static int Main(string[] args){
  try{
   using(var key=Registry.CurrentUser.OpenSubKey(Reg)){
    if(key==null)return 1;
    Root=key.GetValue("InstallLocation") as string;
    if(String.IsNullOrEmpty(Root)||!Path.IsPathRooted(Root)||!Directory.Exists(Root))return 1;
   }
   string self=Assembly.GetExecutingAssembly().Location;
   if(String.Equals(self,UndoPath(),StringComparison.OrdinalIgnoreCase)){
    string tmp=Path.Combine(Path.GetTempPath(),"AxolBeam-"+Guid.NewGuid()+".exe");
    File.Copy(self,tmp);Process.Start(new ProcessStartInfo(tmp,"/confirm"){UseShellExecute=false,WorkingDirectory=Path.GetTempPath()});return 0;
   }
   if(args.Length!=1||args[0]!="/confirm"||!File.Exists(UndoPath())||HashFile(self)!=HashFile(UndoPath()))return 1;
   if(MessageBox.Show(T("remove"),Name,MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)==MessageBoxResult.Yes){
    Remove(); MessageBox.Show(T("removed"),Name);
   }
   return 0;
  }catch{MessageBox.Show(T("locked"),Name);return 1;}
 }
#else
 static void Unpack(string dir,Action<int> progress){
  using(var raw=Resource("zip")){
   if(Hash(raw)!=new StreamReader(Resource("digest")).ReadToEnd())throw new InvalidDataException();
   raw.Position=0;
   using(var zip=new ZipArchive(raw,ZipArchiveMode.Read)){
    int last=-1,i=0;
    foreach(var e in zip.Entries){
     if(!e.FullName.StartsWith("AxolBeam/"))throw new InvalidDataException();
     var path=FileAt(dir,e.FullName.Substring(9));
     Directory.CreateDirectory(Path.GetDirectoryName(path));
     using(var f=new FileStream(path,FileMode.CreateNew))using(var stream=e.Open())stream.CopyTo(f);
     int now=++i*97/zip.Entries.Count;if(last!=now){progress(now);last=now;}
    }
   }
  }
 }
 static bool Exists(bool desktop){
  return Directory.Exists(Root)||File.Exists(Root)||File.Exists(Link(Menu))||(desktop&&File.Exists(Link(Desktop)));
 }
 static void Install(bool desktop,Action<int> progress){
  if(Directory.Exists(Root)||File.Exists(Root))throw new IOException(T("taken"));
  if(Exists(desktop)||Registry.CurrentUser.OpenSubKey(Reg)!=null)throw new InvalidOperationException(T("exists"));
  string stage=Root+"-"+Guid.NewGuid();
  bool moved=false,menu=false,desk=false,reg=false,created=false;
  try{
   if(Directory.Exists(stage)||File.Exists(stage))throw new IOException();
   Directory.CreateDirectory(stage);created=true;
   Unpack(stage,progress);
   using(var f=new FileStream(Path.Combine(stage,"Uninstall.exe"),FileMode.CreateNew))using(var src=Resource("remove"))src.CopyTo(f);
   Directory.Move(stage,Root);moved=true;
   Shortcut(Menu,true);menu=true;
   if(desktop){Shortcut(Desktop,true);desk=true;}
   using(var key=Registry.CurrentUser.CreateSubKey(Reg)){
    reg=true;
    key.SetValue("DisplayName",Name);key.SetValue("DisplayVersion","0.1.0.3");
    key.SetValue("InstallLocation",Root);key.SetValue("DisplayIcon",Path.Combine(Root,"AxolBeam.exe"));
    key.SetValue("UninstallString","\""+UndoPath()+"\"");
    key.SetValue("NoModify",1);key.SetValue("NoRepair",1);
   }
   progress(100);
  }catch{
   if(!created)throw;
   if(reg)Registry.CurrentUser.DeleteSubKey(Reg,false);
   if(menu)Shortcut(Menu,false);if(desk)Shortcut(Desktop,false);
   string d=moved?Root:stage;
   Clean(d);File.Delete(Path.Combine(d,"Uninstall.exe"));Empty(d);throw;
  }
 }
 static string Target(string input){
  string path=Environment.ExpandEnvironmentVariables(input.Trim()).TrimEnd('\\');
  if(path.Length<4||path.Length>150||path[1]!=':'||path[2]!='\\'||path.IndexOf(':',2)>=0||
     path.IndexOfAny(new[]{'/','*','?','"','<','>','|'})>=0)throw new IOException(T("invalid"));
  foreach(string part in path.Substring(3).Split('\\')){
   if(part.Length==0||part.EndsWith(".")||part.EndsWith(" "))throw new IOException(T("invalid"));
  }
  path=Path.GetFullPath(path);
  if(new DriveInfo(path.Substring(0,3)).DriveType!=DriveType.Fixed)throw new IOException(T("invalid"));
  for(string p=Path.GetDirectoryName(path);p!=null;p=Path.GetDirectoryName(p))
   if(!Directory.Exists(p)||(File.GetAttributes(p)&FileAttributes.ReparsePoint)!=0)throw new IOException(T("invalid"));
  if(Directory.Exists(path)||File.Exists(path))throw new IOException(T("taken"));
  return path;
 }
 static void Page(Window w,string state,string error=null){
  bool busy=state=="working",done=state=="done",failed=state=="error";
  w.Title=T("title");
  ((TextBlock)w.FindName("Heading")).Text=T(state);
  ((TextBlock)w.FindName("Stage")).Text=T("stage");
  ((TextBlock)w.FindName("Description")).Text=T(busy?"wait":done?"next":failed?error:"lead");
  var hint=(TextBlock)w.FindName("Hint");
  hint.Text=busy||failed?"":T("note");
  ((TextBlock)w.FindName("Label")).Text=T("path");
  ((CheckBox)w.FindName("Shortcut")).Content=T("desktop");
  ((Button)w.FindName("Browse")).Content=T("browse");
  var lang=(Button)w.FindName("Language");lang.Content=T("language");lang.IsEnabled=!busy;
  var go=(Button)w.FindName("Go");go.Content=T(done?"finish":failed?"retry":"install");
  var cancel=(Button)w.FindName("Cancel");cancel.Content=T("cancel");
  go.Visibility=busy?Visibility.Hidden:Visibility.Visible;
  cancel.Visibility=busy||done?Visibility.Collapsed:Visibility.Visible;
  ((FrameworkElement)w.FindName("Options")).Visibility=busy||done?Visibility.Collapsed:Visibility.Visible;
  var bar=(ProgressBar)w.FindName("Bar");
  bar.Visibility=busy||done?Visibility.Visible:Visibility.Collapsed;
  bar.Value=done?100:0;
 }
 static Window Wizard(){
  Window w=(Window)XamlReader.Load(Resource("ui"));
  w.Width=Math.Min(w.Width,SystemParameters.WorkArea.Width);w.Height=Math.Min(w.Height,SystemParameters.WorkArea.Height);
  var image=new BitmapImage();image.BeginInit();image.StreamSource=Resource("logo");image.CacheOption=BitmapCacheOption.OnLoad;image.EndInit();
  ((Image)w.FindName("Mascot")).Source=image;
  var loc=(TextBox)w.FindName("Location");
  loc.Text=@"%LOCALAPPDATA%\Programs\AxolBeam";
  var desk=(CheckBox)w.FindName("Shortcut");
  var bar=(ProgressBar)w.FindName("Bar");
  string state="welcome",error=null;
  Page(w,state);
  ((Button)w.FindName("Language")).Click+=delegate{
   Language=Language=="de"?"en":"de";Page(w,state,error);
  };
  ((Button)w.FindName("Browse")).Click+=delegate{
   using(var picker=new System.Windows.Forms.FolderBrowserDialog()){
    picker.Description=T("choose");
    picker.RootFolder=Environment.SpecialFolder.Desktop;
    picker.SelectedPath=Path.GetDirectoryName(Root);
    if(picker.ShowDialog()==System.Windows.Forms.DialogResult.OK){
     loc.Text=Path.Combine(picker.SelectedPath,Name);loc.CaretIndex=loc.Text.Length;
     state="welcome";Page(w,state);
    }
   }
  };
  ((Button)w.FindName("Cancel")).Click+=delegate{w.Close();};
  w.Closing+=(s,e)=>{e.Cancel=state=="working";};
  ((Button)w.FindName("Go")).Click+=async delegate{
   if(state=="done"){w.Close();return;}
   if(state=="working")return;
   bool shortcut=desk.IsChecked==true;
   try{
    Root=Target(loc.Text);
    state="working";Page(w,state);
    await Task.Run(()=>Install(shortcut,n=>w.Dispatcher.Invoke(new Action(()=>{bar.Value=n;}))));
    state="done";
   }catch(Exception e){
    error=e.Message==T("exists")?"exists":e.Message==T("taken")?"taken":state=="working"?"failed":"invalid";
    state="error";
   }
   Page(w,state,error);
  };
  return w;
 }
#if CHECK
 static int Check(){
  foreach(string lang in new[]{"de","en"}){
   Language=lang;var w=Wizard();var g=(Grid)w.FindName("Surface");
   foreach(string state in new[]{"welcome","working","done","error"}){
    Page(w,state,"taken");
    if(state=="working")((ProgressBar)w.FindName("Bar")).Value=56;
    g.Measure(new Size(866,497));g.Arrange(new Rect(0,0,866,497));g.UpdateLayout();
    var bmp=new RenderTargetBitmap(866,497,96,96,PixelFormats.Pbgra32);
    bmp.Render(g);var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));
    using(var file=File.Create("Setup-"+lang+"-"+state+".png"))enc.Save(file);
   }
   w.Close();
  }
  string temp=Environment.CurrentDirectory;
  Root=Target(Path.Combine(temp,"Neuer Ordner ä"));
  if(Root!=Path.Combine(temp,"Neuer Ordner ä"))throw new Exception("Path");
  foreach(string bad in new[]{temp,"relative",temp+@"\..\unsafe",temp+@"\file:stream"}){
   try{Target(bad);throw new Exception("Unexpected folder");}catch(IOException){}
  }
  Unpack(Root,n=>{});
  if(!File.Exists(Path.Combine(Root,"AxolBeam.exe")))throw new IOException();
  var custom=Path.Combine(Root,"notes.txt");File.WriteAllText(custom,"keep");
  Clean(Root);
  if(!File.Exists(custom)||Directory.GetFiles(Root,"*",SearchOption.AllDirectories).Length!=1)throw new IOException("Cleanup");
  File.Delete(custom);Empty(Root);
  return 0;
 }
#endif
 [STAThread] static int Main(){
#if CHECK
  try{return Check();}catch(Exception ex){Console.Error.WriteLine(ex.ToString());return 1;}
#else
  if(Environment.OSVersion.Version.Build<17763||!Environment.Is64BitOperatingSystem){MessageBox.Show(T("platform"),Name);return 1;}
  new Application().Run(Wizard());return 0;
#endif
 }
#endif
}
