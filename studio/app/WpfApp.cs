// LUK.GG Studio: independently written WPF frontend. MIT license.
// Batch D: one Characters page (single preview with EDIT / OUTFIT / REPLACE), Play grouped per
// configured character with master switches, About. Batch D correction: donor edits are dependencies
// of replacements (donorUse), not direct customizations; race-safe selection saving. C# 5 (the in-box .NET Framework compiler).
using System;
using System.Collections;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shell;
using System.Windows.Threading;

[assembly: AssemblyTitle("LUK.GG Studio")]
[assembly: AssemblyProduct("LUK.GG Studio")]

namespace LukGG {
    static class Desktop {
        [STAThread] public static int Main(string[] args) {
            string mode=args.Length>1?args[0]:"";
            bool tool=mode=="--render"||mode=="--render-snapshot"||mode=="--validate-ui"||mode=="--verify-ui-state"||mode=="--verify-wardrobe-ui",first;
            var mutex=new System.Threading.Mutex(true,@"Local\LukGGStudio",out first);
            if(!first&&!tool){if(!Native.ActivateExisting())MessageBox.Show("LUK.GG Studio is already open.");return 0;}
            if(!tool)Native.RecordInstallation();
            try {
                var app=new Application{ShutdownMode=ShutdownMode.OnMainWindowClose};
                var studio=new Studio(tool);
                if(mode=="--verify-wardrobe-ui"){studio.VerifyWardrobeUi(args[1]);return 0;}
                if(mode=="--verify-ui-state"){studio.VerifyUiState(args[1]);return 0;}
                if(mode=="--validate-ui"){File.WriteAllText(args[1],"LUK.GG WPF controls and event wiring loaded successfully.");return 0;}
                if(mode=="--render-snapshot"){
                    // --render-snapshot <png> <status.json> <page> [width height scale [characterId [variant]]]
                    // page "replace[:same|:other:<donorId>[:edited]]" renders the Replace dialog of the chosen slot
                    if(args.Length>3&&args[3].StartsWith("replace")){studio.dialogShot=args[1];studio.dialogPreset=args[3].Length>8?args[3].Substring(8):null;}
                    studio.LoadSnapshot(args[2],args.Length>3?args[3]:"characters",args.Length>7?args[7]:"",args.Length>8?args[8]:"");
                    if(studio.dialogShot!=null){studio.ShotReplace();return 0;}
                    if(args.Length>3&&args[3]=="outfit-menu"){studio.menuShot=args[1];studio.ShotOutfitMenu();return 0;}
                    if(args.Length>3&&args[3]=="settings"){studio.RenderSettings(args[1],args.Length>6?Double.Parse(args[6],CultureInfo.InvariantCulture):1.0);return 0;}
                    studio.Render(args[1],args.Length>4?Int32.Parse(args[4]):1280,args.Length>5?Int32.Parse(args[5]):820,args.Length>6?Double.Parse(args[6],CultureInfo.InvariantCulture):1.0);return 0;}
                if(mode=="--render"){studio.LoadPreview(args.Length>2?args[2]:"characters");studio.Render(args[1],1280,820,1.0);return 0;}
                app.Run(studio.Window);GC.KeepAlive(mutex);return 0;
            } catch(Exception error){if(tool)File.WriteAllText(args[1]+".error.txt",error.ToString());else MessageBox.Show(error.ToString(),"LUK.GG Studio");return 1;}
        }
    }

    // alpha.4: single-instance activation and the per-user installation record the official
    // launcher's Studio button reads (%LOCALAPPDATA%\LUK.GG Studio\studio.json).
    static class Native {
        [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hWnd);
        [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hWnd,int cmd);
        [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool IsIconic(IntPtr hWnd);
        public static bool ActivateExisting(){
            try{
                var me=Process.GetCurrentProcess();
                foreach(var p in Process.GetProcessesByName(me.ProcessName)){
                    if(p.Id==me.Id||p.MainWindowHandle==IntPtr.Zero)continue;
                    if(IsIconic(p.MainWindowHandle))ShowWindow(p.MainWindowHandle,9);
                    return SetForegroundWindow(p.MainWindowHandle);
                }
            }catch(Exception){}
            return false;
        }
        public static void RecordInstallation(){
            try{
                string exe=Process.GetCurrentProcess().MainModule.FileName;
                if(!String.Equals(Path.GetFileName(exe),"LUK.GG.exe",StringComparison.OrdinalIgnoreCase)||exe.StartsWith(@"\\"))return;
                if(!File.Exists(Path.Combine(Path.GetDirectoryName(exe),"app","release.json")))return;
                string folder=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"LUK.GG Studio");
                Directory.CreateDirectory(folder);
                string text=new JavaScriptSerializer().Serialize(new Dictionary<string,object>{{"executable",exe},{"recorded",DateTime.UtcNow.ToString("o")}});
                string target=Path.Combine(folder,"studio.json"),tmp=target+".tmp";
                if(File.Exists(target)&&File.ReadAllText(target).Contains(new JavaScriptSerializer().Serialize(exe)))return;
                File.WriteAllText(tmp,text,new UTF8Encoding(false));
                if(File.Exists(target))File.Replace(tmp,target,null);else File.Move(tmp,target);
            }catch(Exception){}
        }
    }

    // One appearance (character + exact model variant) from the catalog, with its references.
    sealed class Appearance {
        public string Id,Skin,Variant,Name,OutfitName,Kind,Preview,PreviewBack,Art;public Dictionary<string,object> Data;
        public override string ToString(){return OutfitName+" · "+Skin.Split('_').Last();}
    }
    sealed class Replacement {public string Name,Mode,DonorId,DonorVariant,DonorSkin,DonorSlot,DonorEdit;}
    // One original outfit slot of a character: gameplay outfits, pajamas, or donor-only variants.
    sealed class Slot {
        public string Key,Id,Variant,Skin,Kind,Role,OutfitName,Edit;public List<Replacement> Replacements=new List<Replacement>();
        public string RoleLabel{get{return Role=="gameplay"?"Gameplay outfit":Role=="dorm"?"Pajamas":"Donor-only variant";}}
        public string Number{get{return Skin.Split('_').Last();}}
    }
    sealed class CharacterItem:INotifyPropertyChanged {
        public string Id{get;set;}public string Name{get;set;}public List<Slot> Slots=new List<Slot>();
        ImageSource portrait;public ImageSource Portrait{get{return portrait;}set{portrait=value;Changed("Portrait");Changed("Icon");}}
        public ImageSource Icon{get{return portrait;}}public string Label{get{return Name;}}public string Details{get{return Name+" ("+Id+")";}}
        string summary,badge;
        public string Summary{get{return summary;}set{summary=value;Changed("Summary");}}
        public string Badge{get{return badge;}set{badge=value;Changed("Badge");Changed("BadgeVisibility");}}
        public Visibility BadgeVisibility{get{return String.IsNullOrEmpty(badge)?Visibility.Collapsed:Visibility.Visible;}}
        public event PropertyChangedEventHandler PropertyChanged;
        void Changed(string name){if(PropertyChanged!=null)PropertyChanged(this,new PropertyChangedEventArgs(name));}
    }
    sealed class LibraryEntry {public string Name,Kind,Display,Owner;public string[] Targets;}
    sealed class Option {public string Id,Label;public override string ToString(){return Label;}}

    sealed class Studio {
        public readonly Window Window;
        readonly string root=AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        readonly JavaScriptSerializer json=new JavaScriptSerializer{MaxJsonLength=int.MaxValue};
        readonly object serviceGate=new object();
        readonly bool tool;
        readonly DispatcherTimer sessionRefresh=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(300)};
        readonly DispatcherTimer referenceRefresh=new DispatcherTimer{Interval=TimeSpan.FromSeconds(2)};
        readonly DispatcherTimer editSync=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(250)};
        readonly DispatcherTimer saveTimer=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(700)};
        FileSystemWatcher sessionWatcher,editWatcher,keptWatcher;bool syncQueued,syncing,savePending;
        double lastSync=(DateTime.UtcNow-new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc)).TotalSeconds;
        readonly string[] actionNames={"EditButton","OutfitButton","ReplaceButton","MoreButton","PrepareSelection","StartGame","Restore","OpenGuide","OpenProgram","OpenSource","RefreshGame","RetryReferences","ReportBug","OpenLogs"};
        Dictionary<string,object> state;
        List<Appearance> appearances=new List<Appearance>();
        List<CharacterItem> characters=new List<CharacterItem>();
        readonly Dictionary<string,LibraryEntry> library=new Dictionary<string,LibraryEntry>();
        readonly HashSet<string> on=new HashSet<string>(),charactersOff=new HashSet<string>(),expanded=new HashSet<string>();
        readonly Dictionary<string,string> donorUse=new Dictionary<string,string>(),ownerMemory=new Dictionary<string,string>();int draftVersion;bool saving;
        readonly Dictionary<string,bool> savedParked=new Dictionary<string,bool>();
        CharacterItem currentCharacter;Slot currentSlot;
        bool busy,filling,refreshing,checkingSession,checkingReferences,closed;int actionVersion;

        T E<T>(string name)where T:class {var value=Window.FindName(name)as T;if(value==null)throw new Exception("UI element missing: "+name);return value;}
        void Text(string name,string value){E<TextBlock>(name).Text=value;}
        void Click(string name,Func<Task> action){E<Button>(name).Click+=async(s,e)=>{if(!busy)await action();};}

        public Studio(bool toolMode){
            tool=toolMode;
            using(var f=File.OpenRead(Path.Combine(root,"app","Window.xaml")))Window=(Window)XamlReader.Load(f);
            var release=json.DeserializeObject(File.ReadAllText(Path.Combine(root,"app","release.json")))as Dictionary<string,object>;
            Text("VersionText","Studio "+S(release,"version"));
            Text("AboutVersionText","Version "+S(release,"version")+" (Windows build "+S(release,"build")+")  ·  "+S(release,"date"));
            var changes=Path.Combine(root,"CHANGELOG.md");E<TextBox>("ChangelogText").Text=File.Exists(changes)?File.ReadAllText(changes):"See CHANGELOG.md in the program folder.";
            WindowChrome.SetWindowChrome(Window,new WindowChrome{CaptionHeight=0,ResizeBorderThickness=new Thickness(6),CornerRadius=new CornerRadius(12),GlassFrameThickness=new Thickness(0),UseAeroCaptionButtons=false});
            var area=SystemParameters.WorkArea;Window.Width=Math.Min(Window.Width,area.Width*.96);Window.Height=Math.Min(Window.Height,area.Height*.96);Window.MinWidth=Math.Min(Window.MinWidth,Window.Width);Window.MinHeight=Math.Min(Window.MinHeight,Window.Height);
            var icon=Path.Combine(root,"assets","lukgg.ico");if(File.Exists(icon))using(var f=File.OpenRead(icon))Window.Icon=BitmapFrame.Create(f,BitmapCreateOptions.None,BitmapCacheOption.OnLoad);
            E<Button>("Close").Click+=(s,e)=>Window.Close();E<Button>("Minimize").Click+=(s,e)=>Window.WindowState=WindowState.Minimized;
            E<Button>("Maximize").Click+=(s,e)=>Window.WindowState=Window.WindowState==WindowState.Maximized?WindowState.Normal:WindowState.Maximized;
            E<Grid>("TitleBar").MouseLeftButtonDown+=(s,e)=>{if(e.OriginalSource is TextBlock||e.OriginalSource is Grid){if(e.ClickCount==2)Window.WindowState=Window.WindowState==WindowState.Maximized?WindowState.Normal:WindowState.Maximized;else Window.DragMove();}};
            foreach(string page in new[]{"Characters","Play","About"}){string selected=page;E<RadioButton>("Nav"+page).Checked+=(s,e)=>ShowPage(selected);}
            Window.PreviewKeyDown+=OnKey;
            E<TextBox>("CharacterSearch").TextChanged+=(s,e)=>FilterCharacters();
            E<ListBox>("CharacterList").SelectionChanged+=(s,e)=>{if(filling)return;var c=E<ListBox>("CharacterList").SelectedItem as CharacterItem;if(c!=null&&c!=currentCharacter)SelectCharacter(c,null);};
            E<CheckBox>("BackView").Checked+=(s,e)=>ShowSlot();E<CheckBox>("BackView").Unchecked+=(s,e)=>ShowSlot();
            Click("EditButton",EditCurrent);
            E<Button>("OutfitButton").Click+=(s,e)=>{if(!busy)ShowOutfitMenu();};
            Click("ReplaceButton",ReplaceCurrent);
            E<Button>("OutfitButton").Content=IconText("IconOutfit","OUTFIT ▾");E<Button>("ReplaceButton").Content=IconText("IconReplace","REPLACE");E<Button>("EditButton").Content=IconText("IconEdit","EDIT");
            E<CheckBox>("SlotSwitch").Click+=(s,e)=>{if(!busy)ToggleSlot(E<CheckBox>("SlotSwitch").IsChecked==true);};
            E<Button>("MoreButton").Click+=(s,e)=>{if(!busy)ShowMoreMenu();};
            E<Button>("InfoButton").Click+=(s,e)=>{var tip=E<Button>("InfoButton").ToolTip as ToolTip;if(tip!=null){tip.PlacementTarget=E<Button>("InfoButton");tip.IsOpen=!tip.IsOpen;}};
            E<ComboBox>("LanguageChoice").SelectionChanged+=(s,e)=>{if(!filling){ScheduleSave();UpdateStart();}};
            foreach(string name in new[]{"NoFade","CloseAfterStart"}){var toggle=E<CheckBox>(name);toggle.Checked+=(s,e)=>{if(!filling){ScheduleSave();UpdateStart();}};toggle.Unchecked+=(s,e)=>{if(!filling){ScheduleSave();UpdateStart();}};}
            // alpha.4: camera angles and render distance become Studio's choice only once changed here.
            {var angles=E<CheckBox>("EnhancedAngles");RoutedEventHandler changed=(s,e)=>{if(!filling){anglesChosen=true;ScheduleSave();UpdateStart();}};angles.Checked+=changed;angles.Unchecked+=changed;}
            // alpha.5: shared LUK.GG settings and the official tools (General / Tools sections).
            E<CheckBox>("AutoUpdate").Click+=async(s,e)=>{if(filling)return;var on=E<CheckBox>("AutoUpdate").IsChecked==true;await SaveShared(new Dictionary<string,object>{{"autoUpdate",on}});};
            E<Button>("CheckUpdates").Click+=async(s,e)=>{
                // Codex review: one check at a time, outside the lock local actions use (a slow
                // network never delays Prepare/Start); the check only reads and caches its result.
                var button=E<Button>("CheckUpdates");if(!button.IsEnabled)return;button.IsEnabled=false;Text("CoreStatus","Checking the signed official release…");
                try{var r=await Task.Run(()=>BackendCore("core-check-updates",null));Text("CoreStatus",CoreLine()+Environment.NewLine+S(r,"message"));}
                catch(Exception ex){Text("CoreStatus",CoreLine()+Environment.NewLine+"Update check failed: "+ex.Message);}
                finally{button.IsEnabled=true;}};
            E<Button>("OpenModsFolder").Click+=(s,e)=>{var dir=S(D(D(state,"gameSettings"),"general"),"modDir");if(Directory.Exists(dir))Process.Start(new ProcessStartInfo("explorer.exe",Quote(dir)){UseShellExecute=false});};
            E<Button>("OpenLauncher").Click+=async(s,e)=>{E<Popup>("SettingsPopup").IsOpen=false;await Run("open-launcher",null);};
            E<ComboBox>("WikiHotkey").SelectionChanged+=async(s,e)=>{var box=E<ComboBox>("WikiHotkey");var o=box.SelectedItem as Option;if(filling||busy||o==null||o.Id==wikiSaved)return;
                // alpha.6: the save's own result decides what is shown. A failed save puts back the shortcut
                // that is really saved (before its error dialog); a later refresh never undoes a saved one.
                string previous=wikiSaved,failure=null;bool saved=false;Busy(true,"Saving the in-game Wiki shortcut…");box.IsEnabled=false;
                try{var r=await Task.Run(()=>Backend("wiki-setting",new Dictionary<string,object>{{"hotkey",o.Id}}));saved=true;wikiSaved=o.Id;Log(S(r,"message"));Text("WikiNote",S(r,"message"));}
                catch(Exception ex){failure=ex.Message;}
                if(!saved){bool was=filling;filling=true;box.SelectedItem=box.Items.Cast<Option>().FirstOrDefault(x=>x.Id==previous);filling=was;}
                Busy(false);box.IsEnabled=box.Items.Count>0;
                if(!saved){Log(failure);ShowFailure("wiki-setting",failure);}else{var _=RefreshLibraryQuietly();}};
            Click("PrepareSelection",async()=>await Run("prepare",Selection()));
            Click("StartGame",async()=>{if(await Run("start",Selection())&&E<CheckBox>("CloseAfterStart").IsChecked==true)Window.Close();});
            Click("Restore",async()=>await Run("restore",null));
            Click("ReportBug",()=>ReportBug(null,null));Click("OpenLogs",()=>Open("data"));
            Click("OpenGuide",()=>Open("Guide.html"));Click("OpenProgram",()=>Open(""));Click("OpenSource",()=>Open("source"));
            Click("RefreshGame",async()=>{if(await Run("refresh",null))await StartReferences();});
            E<Button>("RetryReferences").Click+=async(s,e)=>await StartReferences();
            saveTimer.Tick+=async(s,e)=>{saveTimer.Stop();await SaveSelection();};
            Window.Closing+=(s,e)=>{if(busy){e.Cancel=true;Text("StatusText","Wait for this operation to finish before closing LUK.GG Studio.");return;}if((savePending||saving)&&state!=null&&!tool){try{Backend("selection-save",Selection());}catch(Exception error){Trace.WriteLine(error.Message);}}};
            var activation=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(300)};
            activation.Tick+=async(s,e)=>{activation.Stop();if(!busy&&state!=null)await RefreshLibraryQuietly();};
            sessionRefresh.Tick+=async(s,e)=>{sessionRefresh.Stop();await RefreshSessionQuietly();};
            referenceRefresh.Tick+=async(s,e)=>await RefreshReferences();
            Window.Closed+=(s,e)=>{closed=true;sessionRefresh.Stop();referenceRefresh.Stop();activation.Stop();editSync.Stop();saveTimer.Stop();if(sessionWatcher!=null)sessionWatcher.Dispose();if(editWatcher!=null)editWatcher.Dispose();if(keptWatcher!=null)keptWatcher.Dispose();};
            Window.Activated+=(s,e)=>{if(!busy&&state!=null){activation.Stop();activation.Start();}};
            editSync.Tick+=async(s,e)=>{editSync.Stop();await SyncEdits();};
            editPreviewTimer.Tick+=async(s,e)=>await PollEditPreviews();
            E<ScrollViewer>("PlayScroll").SizeChanged+=(s,e)=>{var w=E<ScrollViewer>("PlayScroll").ViewportWidth;if(w>0&&(EffectiveColumns(w)!=playColumns||Math.Abs(Math.Min(CardMax,(w-CardGap*(EffectiveColumns(w)-1))/EffectiveColumns(w))-playCardWidth)>1))BuildPlayList();};
            E<Button>("SettingsButton").Click+=(s,e)=>{var popup=E<System.Windows.Controls.Primitives.Popup>("SettingsPopup");popup.IsOpen=!popup.IsOpen;};
            E<Button>("SettingsButton").Content=new System.Windows.Shapes.Path{Data=(Geometry)Window.FindResource("IconSettings"),Style=(Style)Window.FindResource("Icon")};
            if(!tool)Window.Loaded+=async(s,e)=>{WatchEdits();await Reload(true);RequestEditPreviews(null,true);await AskDuplicates();WatchSession();await StartReferences();};
        }

        // ------------------------------------------------------------------ navigation and keys
        void ShowPage(string page){
            E<Grid>("CharactersPage").Visibility=page=="Characters"?Visibility.Visible:Visibility.Collapsed;
            E<FrameworkElement>("PlayPage").Visibility=page=="Play"?Visibility.Visible:Visibility.Collapsed;
            E<Border>("AboutPage").Visibility=page=="About"?Visibility.Visible:Visibility.Collapsed;
            Text("PageCrumb",page.ToUpperInvariant());
        }
        void Navigate(string page){E<RadioButton>("Nav"+page).IsChecked=true;ShowPage(page);}
        void OnKey(object sender,KeyEventArgs e){
            if((Keyboard.Modifiers&ModifierKeys.Control)!=0){
                string page=e.Key==Key.D1||e.Key==Key.NumPad1?"Characters":e.Key==Key.D2||e.Key==Key.NumPad2?"Play":e.Key==Key.D3||e.Key==Key.NumPad3?"About":null;
                if(page!=null){Navigate(page);e.Handled=true;}return;
            }
            if(busy||Keyboard.Modifiers!=ModifierKeys.None||E<Grid>("CharactersPage").Visibility!=Visibility.Visible||Keyboard.FocusedElement is TextBox)return;
            string target=e.Key==Key.E?"EditButton":e.Key==Key.O?"OutfitButton":e.Key==Key.R?"ReplaceButton":null;
            if(target==null)return;var button=E<Button>(target);
            if(button.IsEnabled){button.Focus();button.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));e.Handled=true;}
        }

        // ------------------------------------------------------------------ tool modes
        public void LoadPreview(string page){state=Backend("status",null);Fill(false);Navigate(PageName(page));}
        public void LoadSnapshot(string file,string page,string id,string variant){
            state=json.DeserializeObject(File.ReadAllText(file,Encoding.UTF8))as Dictionary<string,object>;Fill(false);Busy(false);
            var c=characters.FirstOrDefault(x=>x.Id==id);if(c!=null)SelectCharacter(c,String.IsNullOrEmpty(variant)?null:c.Slots.FirstOrDefault(x=>x.Variant==variant));
            if(page=="play-expanded"){foreach(var x in characters)expanded.Add(x.Id);BuildPlayList();}
            Navigate(PageName(page));Text("StatusTitle",IdleTitle());Text("StatusText",S(state,"message"));
        }
        public void ShotReplace(){ReplaceCurrent().Wait(0);}
        static string PageName(string page){page=(page??"").ToLowerInvariant();return page.StartsWith("play")?"Play":page.StartsWith("about")?"About":"Characters";}
        // alpha.5 QA: the Game settings popup's content on its own (popups are separate windows).
        public void RenderSettings(string file,double scale){
            var popup=E<Popup>("SettingsPopup");var border=(FrameworkElement)popup.Child;popup.Child=null;
            var host=new Border{Background=new SolidColorBrush(Color.FromRgb(13,22,36)),Padding=new Thickness(12),Child=border};
            foreach(DictionaryEntry entry in Window.Resources)host.Resources[entry.Key]=entry.Value;
            foreach(var sv in FindVisualChildren<ScrollViewer>(border))sv.MaxHeight=double.PositiveInfinity;
            var bb=border as Border;var scroller=bb!=null?bb.Child as ScrollViewer:null;if(scroller!=null)scroller.MaxHeight=double.PositiveInfinity;
            host.Measure(new Size(400,double.PositiveInfinity));var size=host.DesiredSize;host.Arrange(new Rect(size));host.UpdateLayout();
            var image=new RenderTargetBitmap((int)Math.Ceiling(size.Width*scale),(int)Math.Ceiling(size.Height*scale),96*scale,96*scale,PixelFormats.Pbgra32);image.Render(host);
            var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(image));using(var f=File.Create(file))png.Save(f);
        }
        static IEnumerable<T> FindVisualChildren<T>(DependencyObject root)where T:DependencyObject{
            if(root==null)yield break;
            for(int i=0;i<VisualTreeHelper.GetChildrenCount(root);i++){var c=VisualTreeHelper.GetChild(root,i);if(c is T)yield return (T)c;foreach(var d in FindVisualChildren<T>(c))yield return d;}
        }
        public void Render(string file,int width,int height,double scale){
            var element=(FrameworkElement)Window.Content;element.Width=width;element.Height=height;
            element.Measure(new Size(width,height));element.Arrange(new Rect(0,0,width,height));element.UpdateLayout();
            if(E<FrameworkElement>("PlayPage").Visibility==Visibility.Visible){BuildPlayList();element.UpdateLayout();}  // columns for this size
            Window.Dispatcher.Invoke(new Action(()=>{}),DispatcherPriority.ApplicationIdle);element.UpdateLayout();
            var image=new RenderTargetBitmap((int)Math.Round(width*scale),(int)Math.Round(height*scale),96*scale,96*scale,PixelFormats.Pbgra32);image.Render(element);
            var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(image));using(var f=File.Create(file))png.Save(f);
        }
        static Dictionary<string,object> Model(string id,string name,string skin,string variant,string title,string kind,bool editable){
            return new Dictionary<string,object>{{"id",id},{"name",name},{"skin",skin},{"variant",variant},{"prefab","Assets/ResourcesAssets/Character/Prefab/"+variant+".prefab"},{"outfit_name",title},{"kind",kind},{"category",kind},{"editable",editable}};
        }
        static Dictionary<string,object> Mod(string name,string kind,params string[] targets){return new Dictionary<string,object>{{"name",name},{"kind",kind},{"displayName",name.Replace('_',' ')},{"targets",targets}};}
        // Synthetic library: Metsa (edit + same-character replacement), Abby 001/004 both replaced by
        // Chiyo 012 (a shared donor with a saved edit), Chiyo's own 012 edit (a donor project).
        Dictionary<string,object> Synthetic(){
            var models=new List<Dictionary<string,object>>{
                Model("107002","Metsa","05_cloth_014","pre_1_05_107002","Default outfit","default",true),
                Model("107002","Metsa","05_cloth_019","pre_1_05_107004_t1","Pajamas","dorm",true),
                Model("107002","Metsa","05_cloth_020","pre_1_05_107004","Misty Moon Veil","dorm-special",true),
                Model("107003","Abby","02_cloth_001","pre_1_02_107003","Blue Sky Through the Clouds","default",false),
                Model("107003","Abby","02_cloth_004","pre_1_02_107003_p1","Ode to Dreams of Flight","alternate",false),
                Model("104001","Minamoto Chiyo","06_cloth_001","pre_1_06_104001","Default outfit","default",true),
                Model("104001","Minamoto Chiyo","06_cloth_012","pre_1_06_104001_p1","Alternate outfit","alternate",true),
                Model("104001","Minamoto Chiyo","06_cloth_009","pre_1_06_104002","Whispers of the Long Night","dorm-special",true)};
            string[] chiyo={"pre_1_06_104001","pre_1_06_104001_p1","pre_1_06_104002"};foreach(var m in models)m["replacement_targets"]=chiyo;
            models[6]["savedEdit"]="minamoto_chiyo_012";models[0]["savedEdit"]="metsa_014";
            var pairs=new List<Dictionary<string,object>>();
            foreach(var id in new[]{"107002","107003"}){var own=models.Where(m=>S(m,"id")==id).ToArray();
                foreach(var a in own)foreach(var b in own)if(a!=b)pairs.Add(new Dictionary<string,object>{{"id",id},{"name",S(a,"name")},{"source_variant",S(a,"variant")},{"target_variant",S(b,"variant")},{"target_skin",S(b,"skin")},{"source_name",S(a,"outfit_name")},{"target_name",S(b,"outfit_name")},{"kind",S(b,"kind")}});}
            var data=json.DeserializeObject("{\"selection\":{\"asset\":[],\"assetOff\":[],\"charactersOff\":[],\"donorUse\":{},\"native\":[],\"language\":\"en\",\"noFade\":true,\"closeOnStart\":false},\"languages\":[{\"value\":\"en\",\"label\":\"English\"},{\"value\":\"ja\",\"label\":\"日本語\"}],\"session\":{\"active\":false,\"phase\":\"finished\"},\"gameRunning\":false,\"message\":\"Choose a character, or open Play.\"}")as Dictionary<string,object>;
            data["characters"]=models.ToArray();data["outfitAppearances"]=models.ToArray();data["outfits"]=pairs.ToArray();
            data["assetMods"]=new object[]{
                Mod("metsa_014","asset","outfit-skin:05_cloth_014"),
                Mod("Metsa_014_to_020","outfit","outfit-skin:05_cloth_014","outfit-slot:107002/pre_1_05_107002"),
                Mod("minamoto_chiyo_012","asset","outfit-skin:06_cloth_012"),
                Mod("Abby_as_Chiyo_004_to_012","outfit","outfit-skin:02_cloth_004","outfit-slot:107003/pre_1_02_107003_p1"),
                Mod("Abby_as_Chiyo_001_to_012","outfit","outfit-skin:02_cloth_001","outfit-slot:107003/pre_1_02_107003")};
            Func<Dictionary<string,object>,string,object[],Dictionary<string,object>> slot=(m,edit,repl)=>{var role=RoleOf(S(m,"kind"));
                return new Dictionary<string,object>{{"slot",S(m,"id")+"/"+S(m,"variant")},{"id",S(m,"id")},{"variant",S(m,"variant")},{"skin",S(m,"skin")},{"kind",S(m,"kind")},{"role",role},{"outfit_name",S(m,"outfit_name")},
                    {"edit",edit==null?null:new Dictionary<string,object>{{"name",edit}}},{"replacements",repl}};};
            Func<string,Dictionary<string,object>,string,Dictionary<string,object>> replacement=(name,donor,edit)=>new Dictionary<string,object>{{"name",name},{"mode",S(donor,"id")=="107002"?"outfit":"character"},{"donorEdit",edit},
                {"donor",new Dictionary<string,object>{{"id",S(donor,"id")},{"variant",S(donor,"variant")},{"skin",S(donor,"skin")},{"slot",S(donor,"id")+"/"+S(donor,"variant")}}}};
            Func<string,string,Dictionary<string,object>[],Dictionary<string,object>> character=(id,name,slots)=>new Dictionary<string,object>{{"id",id},{"name",name},
                {"gameplay",slots.Where(x=>S(x,"role")=="gameplay").ToArray()},{"dorm",slots.Where(x=>S(x,"role")=="dorm").ToArray()},{"donor",slots.Where(x=>S(x,"role")=="donor").ToArray()}};
            data["outfitSlots"]=new Dictionary<string,object>{{"characters",new object[]{
                character("107002","Metsa",new[]{slot(models[0],"metsa_014",new object[]{replacement("Metsa_014_to_020",models[2],null)}),slot(models[1],null,new object[0]),slot(models[2],null,new object[0])}),
                character("107003","Abby",new[]{slot(models[3],null,new object[]{replacement("Abby_as_Chiyo_001_to_012",models[6],"minamoto_chiyo_012")}),slot(models[4],null,new object[]{replacement("Abby_as_Chiyo_004_to_012",models[6],"minamoto_chiyo_012")})}),
                character("104001","Minamoto Chiyo",new[]{slot(models[5],null,new object[0]),slot(models[6],"minamoto_chiyo_012",new object[0]),slot(models[7],null,new object[0])})}},
                {"sharedDonors",new Dictionary<string,object>{{"104001/pre_1_06_104001_p1",new[]{"107003/pre_1_02_107003","107003/pre_1_02_107003_p1"}}}}};
            var picture=Path.Combine(root,"assets","lukgg.ico");
            data["artwork"]=new Dictionary<string,object>{{"characters",new Dictionary<string,object>{{"107003",picture},{"104001",picture}}},{"appearances",new Dictionary<string,object>{{"pre_1_02_107003_p1",picture},{"pre_1_06_104001_p1",picture}}}};
            data["editPreviews"]=new Dictionary<string,object>{{"entries",new Dictionary<string,object>{{"minamoto_chiyo_012",new Dictionary<string,object>{{"front",picture},{"back",picture}}}}},{"pending",new object[0]},{"failed",new Dictionary<string,object>()}};
            return data;
        }
        void Check(bool condition,string message){if(!condition)throw new Exception(message);}
        bool Listed(string id){return characters.Any(c=>c.Id==id&&c.Slots.Any(Configured));}
        string[] Asset(){return (string[])Selection()["asset"];}
        public void VerifyUiState(string file){
            var snapshot=Synthetic();state=snapshot;Fill(false);Busy(false);
            Check(!E<Button>("StartGame").IsEnabled,"Start enabled before preparation.");
            state["preparedSelection"]=Selection();Availability();
            Check(E<Button>("StartGame").IsEnabled,"A prepared selection could not start.");
            SetOn("metsa_014",true);Check(!E<Button>("StartGame").IsEnabled,"Changing the draft left Start enabled.");
            SetOn("Metsa_014_to_020",true);Check(!on.Contains("metsa_014"),"Two configurations of one outfit slot stayed on together.");
            // --- the switch-reset regression: a save answer that does not repeat names must not switch them off
            var request=Selection();ApplySaved(request,new Dictionary<string,object>{{"saved",true},{"asset",new string[0]},{"assetOff",new string[0]},{"dropped",new string[0]}});
            Check(on.Contains("Metsa_014_to_020"),"A save answer without the names switched them off (the 0.1.0-alpha.1 regression).");
            ApplySaved(request,new Dictionary<string,object>{{"dropped",new[]{"Metsa_014_to_020"}}});Check(!on.Contains("Metsa_014_to_020"),"A name reported as gone stayed on.");
            on.Add("Metsa_014_to_020");
            // --- rapid toggling: the last choice wins, every change is scheduled for saving
            int before=draftVersion;for(int i=0;i<21;i++)SetOn("minamoto_chiyo_012",i%2==0);
            Check(on.Contains("minamoto_chiyo_012")&&draftVersion==before+21,"Rapid toggling lost the last choice.");
            SetOn("minamoto_chiyo_012",false);
            // --- delayed refreshes: an older library snapshot and one missing an entry keep the draft
            var stale=Synthetic();ApplyLibrarySnapshot(stale,true);Check(on.Contains("Metsa_014_to_020"),"A delayed library refresh overwrote a newer choice.");
            var partial=Synthetic();partial["assetMods"]=L(partial,"assetMods").Cast<Dictionary<string,object>>().Where(d=>S(d,"name")!="Metsa_014_to_020").ToArray();
            ApplyLibrarySnapshot(partial,true);Check(on.Contains("Metsa_014_to_020"),"A snapshot taken during a Blender publication dropped a choice.");
            ApplyLibrarySnapshot(Synthetic(),true);Check(Owner("Metsa_014_to_020")=="107002","Owner lost after a partial snapshot.");
            E<CheckBox>("NoFade").IsChecked=false;
            var running=new Dictionary<string,object>{{"session",new Dictionary<string,object>{{"active",true},{"phase","running"}}},{"gameRunning",true}};
            for(int i=0;i<10;i++)ApplySessionSnapshot(running);
            Check(on.Contains("Metsa_014_to_020")&&E<CheckBox>("NoFade").IsChecked==false,"Session refresh lost a draft selection.");
            Check(!E<Button>("PrepareSelection").IsEnabled&&E<Button>("EditButton").IsEnabled&&E<ProgressBar>("ActivityProgress").Visibility==Visibility.Collapsed,"Quiet status refresh blocked browsing or showed progress.");
            var library=Synthetic();library["session"]=D(running,"session");library["gameRunning"]=true;ApplyLibrarySnapshot(library,true);
            Check(on.Contains("Metsa_014_to_020")&&E<CheckBox>("NoFade").IsChecked==false,"Library refresh lost the draft.");
            ApplySessionSnapshot(Synthetic());
            // --- donor-only edit: Abby shows edited Chiyo 012; Chiyo is not configured, not listed, not built directly
            SetOn("Abby_as_Chiyo_004_to_012",true);SetDonorUse("Abby_as_Chiyo_004_to_012","edited");
            Check(!Listed("104001")&&Listed("107003"),"A donor-only edit listed its character in Play.");
            Check(DonorEdits().SequenceEqual(new[]{"minamoto_chiyo_012"})&&!Asset().Contains("minamoto_chiyo_012"),"The donor edit was not a dependency (or became a direct customization).");
            Check(L(D(Selection(),"donorUse"),"x").Count()==0&&S(D(Selection(),"donorUse"),"Abby_as_Chiyo_004_to_012")=="edited","The donor look was not saved.");
            // --- shared donor: both Abby slots use the same edit once
            SetOn("Abby_as_Chiyo_001_to_012",true);SetDonorUse("Abby_as_Chiyo_001_to_012","edited");
            Check(DonorEdits().Length==1&&Conflicts().Count==0,"A shared donor edit was not shared.");
            // --- genuine conflict explained: one slot original, the other edited (same game files)
            SetDonorUse("Abby_as_Chiyo_001_to_012","original");state["preparedSelection"]=PreparedFor();Availability();
            Check(Conflicts().Count==1&&!E<Button>("StartGame").IsEnabled&&(E<TextBlock>("ReadyNote").Text??"").StartsWith("Can't start"),"A shared-file conflict was not explained or allowed Start.");
            SetDonorUse("Abby_as_Chiyo_001_to_012","edited");
            // --- independent direct customization of the donor character
            SetOn("minamoto_chiyo_012",true);
            Check(Listed("104001")&&Asset().Contains("minamoto_chiyo_012")&&DonorEdits().Length==0,"Chiyo's own customization is not independent.");
            Check(DonorUsers("minamoto_chiyo_012").SequenceEqual(new[]{"Abby"})&&DonorUsers("metsa_014").Count==0,"The donor use of a direct edit is not shown.");
            SetOn("minamoto_chiyo_012",false);Check(!Listed("104001")&&DonorEdits().Length==1,"Switching Chiyo's own edit off removed Abby's donor use.");
            // --- master switches park and restore, without touching other characters or donor choices
            SetCharacter("107003",false);var parked=Selection();
            Check(!L(parked,"asset").Cast<string>().Any(n=>n.StartsWith("Abby_"))&&L(parked,"assetOff").Cast<string>().Count(n=>n.StartsWith("Abby_"))==2&&DonorEdits().Length==0,"Abby's master switch did not park her replacements and their donor dependency.");
            Check(L(parked,"asset").Cast<string>().Contains("Metsa_014_to_020"),"The master switch affected another character.");
            SetCharacter("107003",true);Check(Asset().Contains("Abby_as_Chiyo_004_to_012")&&UseOf(ActiveOrFirst(characters.First(c=>c.Id=="107003").Slots[1]))=="edited","Switching Abby back on lost her choices.");
            SetCharacter("107002",false);parked=Selection();
            Check(!L(parked,"asset").Cast<string>().Contains("Metsa_014_to_020")&&L(parked,"assetOff").Cast<string>().Contains("Metsa_014_to_020")&&L(parked,"charactersOff").Cast<string>().Contains("107002"),"The master switch did not park the character's choices.");
            SetCharacter("107002",true);Check(Asset().Contains("Metsa_014_to_020"),"Switching the character back on lost its individual choice.");
            // --- Prepare/Start compare donor dependencies too
            state["preparedSelection"]=PreparedFor();Availability();Check(E<Button>("StartGame").IsEnabled,"A prepared selection with a donor dependency could not start.");
            SetDonorUse("Abby_as_Chiyo_004_to_012","original");SetDonorUse("Abby_as_Chiyo_001_to_012","original");Check(!E<Button>("StartGame").IsEnabled,"Changing the donor look left Start enabled.");
            SetDonorUse("Abby_as_Chiyo_004_to_012","edited");SetDonorUse("Abby_as_Chiyo_001_to_012","edited");
            // --- Codex review corrections: remaps follow, unknown owners keep their placement, Play re-enables
            on.Add("old_name");donorUse["old_name"]="edited";
            ApplySaved(Selection(),new Dictionary<string,object>{{"remapped",new Dictionary<string,object>{{"old_name","Abby_as_Chiyo_004_to_012"}}},{"dropped",new string[0]}});
            Check(!on.Contains("old_name")&&on.Contains("Abby_as_Chiyo_004_to_012")&&!donorUse.ContainsKey("old_name"),"A remap reported by the save was not applied to the draft.");
            library["orphan_swap"]=new LibraryEntry{Name="orphan_swap",Kind="outfit",Owner="",Targets=new string[0]};savedParked["orphan_swap"]=true;on.Add("orphan_swap");
            Check(((string[])Selection()["assetOff"]).Contains("orphan_swap")&&!Asset().Contains("orphan_swap"),"A parked choice with an unknown owner was unparked.");
            on.Remove("orphan_swap");library.Remove("orphan_swap");savedParked.Remove("orphan_swap");
            Busy(true);expanded.Add("107003");BuildPlayList();Busy(false);
            Check(FindAll<CheckBox>(E<Grid>("PlayList")).All(x=>x.IsEnabled)&&FindAll<RadioButton>(E<Grid>("PlayList")).All(x=>x.IsEnabled),"Play switches stayed disabled after a refresh during an operation.");
            // --- restart: the saved selection loads back exactly (with donor looks)
            var saved=Selection();var restarted=Synthetic();foreach(var entry in saved)D(restarted,"selection")[entry.Key]=entry.Value;
            var keep=new HashSet<string>(on);state=json.DeserializeObject(json.Serialize(restarted))as Dictionary<string,object>;Fill(false);
            Check(on.SetEquals(keep)&&UseOf(characters.First(c=>c.Id=="107003").Slots[1].Replacements[0])=="edited"&&!Listed("104001"),"A restart did not restore the choices.");
            Check(new HashSet<string>(Selection().Keys).SetEquals(new[]{"asset","assetOff","charactersOff","donorUse","language","noFade","closeOnStart","enhancedAngles","renderDistance"}),"Unexpected selection fields (native or profile state leaked).");
            // alpha.4: unset camera angles / distance stay unset (the launcher's values are kept); explicit false and 0 are kept.
            Check(Selection()["enhancedAngles"]==null&&Selection()["renderDistance"]==null,"Unset game settings were sent as choices.");
            {object prepared0;state.TryGetValue("preparedSelection",out prepared0);state["preparedSelection"]=Selection();
            E<CheckBox>("EnhancedAngles").IsChecked=true;E<CheckBox>("EnhancedAngles").IsChecked=false;
            Check(Selection()["enhancedAngles"] is bool&&!(bool)Selection()["enhancedAngles"]&&Selection()["renderDistance"]==null,"Explicit false camera setting was lost, or a render distance was sent from Studio.");
            Check(!PreparedDraft(),"A changed game setting kept the prepared state.");
            state["preparedSelection"]=prepared0;anglesChosen=false;}
            Navigate("Play");expanded.Add("107003");BuildPlayList();Render(file+".png",1280,820,1.0);
            // --- alpha.3 pointer hit-testing: only the visible switch track toggles
            var rootElement=(FrameworkElement)Window.Content;var playGrid=E<Grid>("PlayList");
            var switches=FindAll<CheckBox>(playGrid).Where(x=>x.ActualWidth>0).ToArray();Check(switches.Length>=3,"Play switches were not laid out.");
            foreach(var box in switches){
                Check(ToggleAt(rootElement,box.TranslatePoint(new Point(18,10),rootElement))==box,"A click on a visible switch did not reach it.");
                Check(ToggleAt(rootElement,box.TranslatePoint(new Point(41,10),rootElement))==null,"A click just beside a switch track (inside the control) toggled it.");
                Check(ToggleAt(rootElement,box.TranslatePoint(new Point(box.ActualWidth+30,10),rootElement))==null,"A click beside a switch toggled it.");
            }
            var mores=FindAll<Button>(playGrid).Where(x=>x.ActualWidth>0&&(AutomationProperties.GetName(x)??"").StartsWith("More actions")).ToArray();Check(mores.Length>0,"No row menus laid out.");
            foreach(var more in mores){var center=more.TranslatePoint(new Point(more.ActualWidth/2,more.ActualHeight/2),rootElement);
                Check(ToggleAt(rootElement,center)==null&&ButtonAt(rootElement,center)==more,"A click on a row's menu reached a switch.");
                Check(ToggleAt(rootElement,more.TranslatePoint(new Point(-12,more.ActualHeight/2),rootElement))==null,"A click between a switch row and its menu toggled the switch.");}
            Check(PlayColumns(500)==1&&PlayColumns(760)==2&&PlayColumns(1100)==3&&PlayColumns(1700)==4,"Play grid breakpoints are wrong.");
            Navigate("Characters");SelectCharacter(characters.First(x=>x.Id=="107003"),characters.First(x=>x.Id=="107003").Slots[1]);Render(file+".characters.png",1280,820,1.0);
            foreach(var name in new[]{"SlotSwitch","BackView"}){var box=E<CheckBox>(name);if(box.Visibility!=Visibility.Visible||box.ActualWidth<=0)continue;
                {var at=box.TranslatePoint(new Point(18,10),rootElement);var chain=new List<string>();for(DependencyObject x=TopHit(rootElement,at);x!=null&&chain.Count<8;x=VisualTreeHelper.GetParent(x))chain.Add(x.GetType().Name+(x is FrameworkElement&&!String.IsNullOrEmpty(((FrameworkElement)x).Name)?"#"+((FrameworkElement)x).Name:""));
                Check(ToggleAt(rootElement,at)==box,"The "+name+" switch did not take a click on its track: "+at+" "+box.ActualWidth+"x"+box.ActualHeight+" hit "+String.Join(" < ",chain)+" play="+E<FrameworkElement>("PlayPage").Visibility+" chars="+E<Grid>("CharactersPage").Visibility);}
                Check(ToggleAt(rootElement,box.TranslatePoint(new Point(box.ActualWidth+20,10),rootElement))==null,"A click on the "+name+" label or beside it toggled it.");}
            Navigate("Play");
            Check(E<Button>("PrepareSelection").IsEnabled,"Prepare stayed disabled after game exit.");
            Busy(true);Check(!E<Button>("EditButton").IsEnabled&&E<ProgressBar>("ActivityProgress").Visibility==Visibility.Visible,"An explicit operation did not protect its controls.");Busy(false);
            File.WriteAllText(file,json.Serialize(new{sessionUpdates=10,saveAnswerNeverRevertsChoices=true,rapidToggling=true,delayedRefreshKeepsDraft=true,partialSnapshotKeepsDraft=true,
                donorOnlyNotListed=true,sharedDonor=true,sharedFileConflictExplained=true,independentDonorCustomization=true,remapsFollowed=true,unknownOwnerKeepsPlacement=true,playReenabledAfterBusy=true,switchHitTesting=true,adjacentMenuClicks=true,playGridBreakpoints=true,masterSwitchParksAndRestores=true,otherCharactersUnaffected=true,
                preparedComparesDonorEdits=true,restartRestoresChoices=true,noNativeOrProfileFields=true,browsingAvailableDuringGameplay=true,gameFileChangesBlockedDuringGameplay=true,prepareAvailableAfterExit=true,explicitOperationStillProtected=true}));
        }
        // The switch a pointer at `point` (in root coordinates) would toggle, if any.
        // The topmost visual under a point, skipping collapsed/hidden elements and ones that ignore the
        // pointer, as input routing does in a shown window (tool mode never shows the window).
        static DependencyObject TopHit(FrameworkElement root,Point point){
            DependencyObject found=null;
            VisualTreeHelper.HitTest(root,o=>{var u=o as UIElement;return u!=null&&(u.Visibility!=Visibility.Visible||!u.IsHitTestVisible)?HitTestFilterBehavior.ContinueSkipSelfAndChildren:HitTestFilterBehavior.Continue;},
                r=>{found=r.VisualHit;return HitTestResultBehavior.Stop;},new PointHitTestParameters(point));
            return found;
        }
        static CheckBox ToggleAt(FrameworkElement root,Point point){
            DependencyObject at=TopHit(root,point);
            while(at!=null&&at!=root){if(at is CheckBox)return (CheckBox)at;if(at is ButtonBase)return null;at=VisualTreeHelper.GetParent(at);}
            return null;
        }
        static ButtonBase ButtonAt(FrameworkElement root,Point point){
            DependencyObject at=TopHit(root,point);
            while(at!=null&&at!=root){if(at is ButtonBase&&!(at is CheckBox))return (ButtonBase)at;at=VisualTreeHelper.GetParent(at);}
            return null;
        }
        static IEnumerable<T> FindAll<T>(DependencyObject root)where T:DependencyObject{
            foreach(var child in LogicalTreeHelper.GetChildren(root).OfType<DependencyObject>()){if(child is T)yield return (T)child;foreach(var x in FindAll<T>(child))yield return x;}
        }
        Dictionary<string,object> PreparedFor(){var d=Selection();var p=new Dictionary<string,object>{{"asset",d["asset"]},{"language",d["language"]},{"noFade",d["noFade"]}};var donors=DonorEdits();if(donors.Length>0)p["donorEdits"]=donors;return p;}
        public void VerifyWardrobeUi(string file){
            state=Synthetic();Fill(false);Busy(false);
            var metsa=characters.First(x=>x.Id=="107002");
            Check(metsa.Slots.Count(x=>x.Role=="gameplay")==1&&metsa.Slots.Count(x=>x.Role=="dorm")==2,"Metsa's gameplay and two pajama slots are not separate.");
            var chiyo=characters.First(x=>x.Id=="104001");
            Check(chiyo.Slots.Count(x=>x.Role=="gameplay")==2,"Chiyo's two gameplay outfits are not listed.");
            SelectCharacter(metsa,metsa.Slots.First(x=>x.Kind=="dorm"));
            var same=ReplacementChoices(currentSlot,"107002");Check(same.Count==2&&same.All(x=>x.Variant!=currentSlot.Variant),"Same-character outfits for the pajama slot are wrong.");
            var cross=ReplacementChoices(currentSlot,"104001");Check(cross.Any(x=>x.Variant=="pre_1_06_104002"),"Cross-character donor missing.");
            Check(DonorCharacters(currentSlot).Any(x=>x.Id=="104001")&&DonorCharacters(currentSlot).Any(x=>x.Id=="107002"),"Donor characters are not offered.");
            var abby=characters.First(x=>x.Id=="107003");SelectCharacter(abby,abby.Slots[1]);
            Check(DonorCharacters(currentSlot).Any(x=>x.Id=="104001")&&ReplacementChoices(currentSlot,"104001").Any(a=>a.Variant=="pre_1_06_104001_p1"&&HasSavedEdit(a)),"Abby 004 cannot choose Chiyo 012 (or its saved edit).");
            Check(E<Button>("EditButton").Content is StackPanel,"Action buttons lost their icons.");
            var row=Window.Resources[typeof(ListBoxItem)] as Style;Check(row!=null&&row.Setters.OfType<Setter>().Any(x=>x.Property==Control.ForegroundProperty),"List rows have no explicit (readable) foreground.");
            foreach(var name in new[]{"InfoCharacter","SlotList","DonorSection"})Check(Window.FindName(name)==null,"The technical side panel is still present: "+name);
            var look=Find(abby.Id,abby.Slots[0].Variant);look.Art=Path.Combine(root,"assets/lukgg.ico");look.Preview="";look.PreviewBack="";SelectCharacter(abby,abby.Slots[0]);
            Check(E<Image>("PreviewImage").Source==null&&E<TextBlock>("PreviewPlaceholder").Visibility==Visibility.Visible,"A missing reference fell back to unrelated artwork.");
            ApplyPreviewSnapshot(new Dictionary<string,object>{{"phase","rendering"},{"completed",12},{"total",57},{"entries",new object[0]}});
            Check(E<Button>("EditButton").IsEnabled&&E<ProgressBar>("ActivityProgress").Visibility==Visibility.Collapsed,"Background reference updates blocked the UI.");
            SelectCharacter(metsa,metsa.Slots.First(x=>x.Kind=="default"));SetOn("Metsa_014_to_020",true);ShowSlot();
            Check((E<TextBlock>("StateChipText").Text??"").StartsWith("Replaced"),"The effective appearance does not show the replacement.");
            SelectCharacter(chiyo,chiyo.Slots[1]);SetOn("Abby_as_Chiyo_004_to_012",true);SetDonorUse("Abby_as_Chiyo_004_to_012","edited");ShowSlot();
            Check(E<Border>("UsageChip").Visibility==Visibility.Visible&&(E<TextBlock>("UsageChipText").Text??"").Contains("Abby")&&E<TextBlock>("StateChipText").Text=="Original","A donor-only edit is not shown as used for Abby (or shown as Chiyo's own change).");
            // --- alpha.3 artwork: verified pictures where they exist, one consistent glyph otherwise
            Check(PortraitOf("107003") is BitmapImage&&PortraitOf("107002") is DrawingImage,"Portraits: a picture or the fallback glyph is wrong.");
            Check(IconOf("pre_1_02_107003_p1","gameplay") is BitmapImage&&IconOf("pre_1_05_107004_t1","dorm")==Glyph("IconPajamas")&&IconOf("pre_1_05_107002","gameplay")==Glyph("IconOutfit"),"Outfit/pajama icons or fallbacks are wrong.");
            Check(characters.First(x=>x.Id=="107003").Portrait is BitmapImage,"The browser row has no portrait.");
            // --- edited previews: the edit's own render, never the original standing in for it
            var abby4=abby.Slots[1];SetOn("Abby_as_Chiyo_004_to_012",true);SetDonorUse("Abby_as_Chiyo_004_to_012","edited");SelectCharacter(abby,abby4);
            Check(E<Image>("PreviewImage").Source!=null&&E<TextBlock>("PreviewPlaceholder").Visibility==Visibility.Collapsed,"The edited donor's render is not shown.");
            var previews=D(state,"editPreviews");var ready=D(previews,"entries");var kept=ready["minamoto_chiyo_012"];ready.Remove("minamoto_chiyo_012");ShowSlot();
            Check(E<Image>("PreviewImage").Source==null&&(E<TextBlock>("PreviewPlaceholder").Text??"").StartsWith("Rendering"),"A missing edited render showed the original instead.");
            D(previews,"failed")["minamoto_chiyo_012"]="test failure";ShowSlot();
            Check(E<Image>("PreviewImage").Source==null&&(E<TextBlock>("PreviewPlaceholder").Text??"").StartsWith("Edited preview unavailable"),"A failed edited render is not explained.");
            D(previews,"failed").Remove("minamoto_chiyo_012");ready["minamoto_chiyo_012"]=kept;SetDonorUse("Abby_as_Chiyo_004_to_012","original");ShowSlot();
            Check((E<TextBlock>("PreviewPlaceholder").Text??"").Contains("being prepared"),"The original look did not use the original reference.");
            SetDonorUse("Abby_as_Chiyo_004_to_012","edited");
            Navigate("Characters");Render(file+".png",1280,820,1.0);
            SelectCharacter(abby,abby.Slots[1]);dialogShot=file+".replace.png";dialogPreset="other:104001:edited";ReplaceCurrent().Wait(0);dialogShot=null;dialogPreset=null;
            Check(File.Exists(file+".replace.png"),"The Replace dialog did not render.");
            File.WriteAllText(file,json.Serialize(new{gameplayAndPajamaSlots=true,twoGameplayOutfits=true,sameCharacterChoices=true,crossCharacterChoices=true,donorCharacters=true,abbyChoosesEditedChiyo=true,iconsOnActions=true,portraitsAndOutfitIcons=true,fallbackGlyphs=true,editedPreviewShown=true,editedPreviewNeverOriginal=true,editedPreviewFailureExplained=true,readableListRows=true,technicalPanelRemoved=true,missingReferenceDoesNotShowOtherArt=true,backgroundReferencesDoNotBlockUi=true,effectiveReplacementShown=true,donorUseShown=true,replaceDialogRendered=true,gameLaunched=false}));
        }

        // ------------------------------------------------------------------ state
        // Batch D correction. The draft (on, charactersOff, donorUse) is the user's latest choice and
        // the only thing the UI saves. Background refreshes and delayed save answers never rewrite it;
        // only a name the service reports as gone from the library is removed, and that is logged.
        bool Playing(){return state!=null&&(S(D(state,"session"),"active")=="True"||S(state,"gameRunning")=="True");}
        string Owner(string name){LibraryEntry entry;if(name!=null&&library.TryGetValue(name,out entry)&&!String.IsNullOrEmpty(entry.Owner))return entry.Owner;string remembered;return name!=null&&ownerMemory.TryGetValue(name,out remembered)?remembered:"";}
        bool IsOn(string name){return name!=null&&on.Contains(name)&&!Parked(name);}
        // Parked under a switched-off character. While a name's owner is unknown (a cold start before
        // the roster is read), its saved placement is kept instead of guessing (Codex review).
        bool Parked(string name){var owner=Owner(name);if(owner!="")return charactersOff.Contains(owner);bool saved;return savedParked.TryGetValue(name,out saved)&&saved;}
        // A replacement shows its donor's original look or the donor's saved edit ("edited").
        string UseOf(Replacement r){string use;return r!=null&&donorUse.TryGetValue(r.Name,out use)?use:"original";}
        bool UsesDonorEdit(Replacement r){return r!=null&&r.DonorEdit!=null&&UseOf(r)=="edited";}
        IEnumerable<Replacement> AllReplacements(){return characters.SelectMany(c=>c.Slots).SelectMany(s=>s.Replacements);}
        // Donor edits built only for enabled replacements (not switched on for their own character).
        string[] DonorEdits(){return AllReplacements().Where(r=>IsOn(r.Name)&&UsesDonorEdit(r)&&!IsOn(r.DonorEdit)).Select(r=>r.DonorEdit).Distinct().OrderBy(n=>n,StringComparer.Ordinal).ToArray();}
        bool DonorReferenced(string edit){return edit!=null&&AllReplacements().Any(r=>r.DonorEdit==edit);}
        // Where enabled replacements show this saved edit: another character by name, the edit's own
        // character by outfit ("outfit 018").
        List<string> DonorUsers(string edit){
            if(edit==null)return new List<string>();string self=Owner(edit);var result=new List<string>();
            foreach(var c in characters)foreach(var s in c.Slots)if(s.Replacements.Any(r=>r.DonorEdit==edit&&IsOn(r.Name)&&UsesDonorEdit(r))){var label=c.Id==self?"outfit "+s.Number:c.Name;if(!result.Contains(label))result.Add(label);}
            return result;
        }
        // A direct customization: the edit is switched on (or parked) for its own outfit, or no
        // replacement references it as a donor (a plain saved edit, as before).
        bool Direct(Slot s){return s.Edit!=null&&(on.Contains(s.Edit)||!DonorReferenced(s.Edit));}
        bool Configured(Slot s){return Direct(s)||s.Replacements.Count>0;}
        bool SlotActive(Slot s){return Active(s)!=null||(Direct(s)&&IsOn(s.Edit));}
        // The shared donor files cannot show both looks at once: explained, never resolved silently.
        string ConflictOf(Replacement r){
            if(r==null||!IsOn(r.Name)||r.DonorEdit==null||UseOf(r)!="original")return null;
            if(IsOn(r.DonorEdit))return "Set to the original look, but the donor's own edit is on. They share game files: choose Edited or switch that edit off.";
            if(AllReplacements().Any(x=>x!=r&&IsOn(x.Name)&&UsesDonorEdit(x)&&x.DonorEdit==r.DonorEdit))return "Set to the original look, but another replacement uses the donor's edit. They share game files: choose the same look for both.";
            return null;
        }
        List<string> Conflicts(){var list=new List<string>();foreach(var c in characters)foreach(var s in c.Slots)foreach(var r in s.Replacements){var why=ConflictOf(r);if(why!=null)list.Add(c.Name+" · "+s.OutfitName+": "+why);}return list;}
        Dictionary<string,object> Selection(){
            var d=new Dictionary<string,object>();var names=on.OrderBy(n=>n,StringComparer.Ordinal).ToArray();
            d["asset"]=names.Where(n=>!Parked(n)).ToArray();
            d["assetOff"]=names.Where(Parked).ToArray();
            d["charactersOff"]=charactersOff.OrderBy(n=>n,StringComparer.Ordinal).ToArray();
            var uses=new Dictionary<string,object>();foreach(var entry in donorUse.OrderBy(x=>x.Key,StringComparer.Ordinal))uses[entry.Key]=entry.Value;d["donorUse"]=uses;
            var lang=E<ComboBox>("LanguageChoice").SelectedItem as Option;d["language"]=lang==null?"en":lang.Id;
            d["noFade"]=E<CheckBox>("NoFade").IsChecked==true;d["closeOnStart"]=E<CheckBox>("CloseAfterStart").IsChecked==true;
            d["enhancedAngles"]=anglesChosen?(object)(E<CheckBox>("EnhancedAngles").IsChecked==true):null;
            d["renderDistance"]=null;return d;  // alpha.5: module settings are shared, not part of Studio's selection
        }
        bool PreparedDraft(){
            var prepared=D(state,"preparedSelection");if(prepared==null||prepared.Count==0)return false;var draft=Selection();
            if(sharedChanged||S(state,"preparedCoreCurrent")=="False")return false;  // alpha.5: a shared LUK.GG setting changed since Prepare
            foreach(string key in new[]{"language","noFade","enhancedAngles","renderDistance"})if(S(prepared,key)!=S(draft,key))return false;
            if(!new HashSet<string>(L(prepared,"donorEdits").Cast<string>()).SetEquals(DonorEdits()))return false;
            return new HashSet<string>(L(prepared,"asset").Cast<string>()).SetEquals((string[])draft["asset"]);
        }
        void SetOn(string name,bool value){
            if(name==null||!library.ContainsKey(name))return;
            if(value){var mine=library[name].Targets;foreach(var other in on.ToArray())if(other!=name&&library.ContainsKey(other)&&library[other].Targets.Intersect(mine).Any())on.Remove(other);on.Add(name);}
            else on.Remove(name);
            ScheduleSave();RefreshViews();
        }
        void SetDonorUse(string name,string use){if(name==null||(use!="edited"&&use!="original"))return;donorUse[name]=use;ScheduleSave();RefreshViews();}
        void SetCharacter(string id,bool value){if(value)charactersOff.Remove(id);else charactersOff.Add(id);ScheduleSave();RefreshViews();}
        void ScheduleSave(){if(filling)return;draftVersion++;if(tool||state==null)return;savePending=true;saveTimer.Stop();saveTimer.Start();}
        // One save at a time, always of the newest draft when it starts: a later change waits for the
        // running save and is saved after it, so an older draft can never be written last (Codex review).
        async Task SaveSelection(){
            if(closed||!savePending)return;if(busy||saving){saveTimer.Start();return;}
            savePending=false;saving=true;var request=Selection();
            try{var saved=await Task.Run(()=>Backend("selection-save",request));ApplySaved(request,saved);}
            catch(Exception error){Log("Your choices could not be saved yet: "+error.Message);savePending=true;}
            finally{saving=false;}
        }
        async Task WaitForSave(){while(saving)await Task.Delay(40);}
        // The service's answer to a save. Earlier versions removed every name the answer did not repeat,
        // so an answer computed from the wrong library folder switched everything off a second later.
        void ApplySaved(Dictionary<string,object> request,Dictionary<string,object> saved){
            var config=D(state,"selection");foreach(var entry in request)config[entry.Key]=entry.Value;
            // entries renamed by a migration or replaced meanwhile: the draft follows them
            bool moved=false;foreach(var entry in D(saved,"remapped")){string old=entry.Key,now=Convert.ToString(entry.Value,CultureInfo.InvariantCulture);
                if(on.Remove(old)){on.Add(now);moved=true;}string use;if(donorUse.TryGetValue(old,out use)){donorUse.Remove(old);if(!donorUse.ContainsKey(now))donorUse[now]=use;moved=true;}}
            if(moved)RefreshViews();
            var dropped=L(saved,"dropped").Cast<string>().Where(n=>on.Contains(n)).ToArray();  // checked by the service under the publication lock
            if(dropped.Length>0){foreach(var n in dropped)on.Remove(n);Log("No longer in your library, so switched off: "+String.Join(", ",dropped.Select(n=>n.Replace('_',' '))));RefreshViews();}
        }
        void RefreshViews(){UpdateSummaries();ShowSlot();BuildPlayList();UpdateStart();}

        void Fill(bool keepDraft){
            filling=true;
            var config=D(state,"selection");
            appearances=L(state,"characters").Cast<Dictionary<string,object>>().Select(d=>new Appearance{Id=S(d,"id"),Skin=S(d,"skin"),Variant=S(d,"variant"),Name=S(d,"name"),OutfitName=String.IsNullOrEmpty(S(d,"outfit_name"))?"Outfit "+S(d,"skin").Split('_').Last():S(d,"outfit_name"),Kind=S(d,"kind"),Preview=S(d,"preview"),PreviewBack=S(d,"previewBack"),Art=S(d,"art"),Data=d}).ToList();
            BuildCharacters();
            library.Clear();
            foreach(Dictionary<string,object> d in L(state,"assetMods"))library[S(d,"name")]=new LibraryEntry{Name=S(d,"name"),Kind=S(d,"kind"),Display=S(d,"displayName"),Owner=S(d,"owner"),Targets=L(d,"targets").Cast<string>().ToArray()};
            foreach(var c in characters)foreach(var slot in c.Slots){
                if(slot.Edit!=null&&library.ContainsKey(slot.Edit))library[slot.Edit].Owner=c.Id;
                foreach(var r in slot.Replacements)if(library.ContainsKey(r.Name))library[r.Name].Owner=c.Id;
            }
            foreach(var entry in library.Values)if(!String.IsNullOrEmpty(entry.Owner))ownerMemory[entry.Name]=entry.Owner;
            foreach(var entry in library.Values.Where(x=>String.IsNullOrEmpty(x.Owner))){
                var skin=entry.Targets.Where(t=>t.StartsWith("outfit-skin:")).Select(t=>t.Substring(12)).FirstOrDefault();
                var owner=skin==null?null:appearances.FirstOrDefault(a=>a.Skin==skin);entry.Owner=owner==null?"":owner.Id;
            }
            if(!keepDraft){
                on.Clear();foreach(var n in L(config,"asset").Concat(L(config,"assetOff")).Cast<string>())if(library.ContainsKey(n))on.Add(n);
                savedParked.Clear();foreach(var n in L(config,"asset").Cast<string>())savedParked[n]=false;foreach(var n in L(config,"assetOff").Cast<string>())savedParked[n]=true;
                charactersOff.Clear();foreach(var n in L(config,"charactersOff").Cast<string>())charactersOff.Add(n);
                donorUse.Clear();foreach(var entry in D(config,"donorUse"))donorUse[entry.Key]=Convert.ToString(entry.Value,CultureInfo.InvariantCulture);
                E<CheckBox>("NoFade").IsChecked=S(config,"noFade")=="True";E<CheckBox>("CloseAfterStart").IsChecked=S(config,"closeOnStart")=="True";
                FillGameSettings(config);FillSetupCheck();
            }else{
                // alpha.5: shared values may have changed (official launcher); Studio's own draft is untouched
                if(sharedInFlight==0&&sharedPending.Count==0&&!E<Popup>("SettingsPopup").IsOpen)BuildModuleSettings();
                // A snapshot read while a Blender save briefly moves an entry must not drop it from the
                // draft: only the save's own answer (checked under the publication lock) removes names.
                var remap=D(state,"editRemap");foreach(var n in on.ToArray()){var m=remap!=null&&remap.ContainsKey(n)?S(remap,n):n;if(m!=n){on.Remove(n);on.Add(m);}}
            }
            var languages=E<ComboBox>("LanguageChoice");var keepLanguage=keepDraft&&languages.SelectedItem!=null?((Option)languages.SelectedItem).Id:S(config,"language");languages.Items.Clear();
            foreach(Dictionary<string,object>d in L(state,"languages")){var item=new Option{Id=S(d,"value"),Label=S(d,"label")};languages.Items.Add(item);if(item.Id==keepLanguage)languages.SelectedItem=item;}
            if(languages.SelectedIndex<0&&languages.Items.Count>0)languages.SelectedIndex=0;
            Text("CatalogNote",S(state,"catalogNote"));
            Text("Coverage",characters.Count+" characters · "+characters.Sum(c=>c.Slots.Count(s=>s.Role!="donor"))+" outfits");
            Text("StatusTitle",IdleTitle());Text("StatusText",S(state,"message"));
            FilterCharacters();
            filling=false;
            var keep=currentCharacter==null?null:characters.FirstOrDefault(x=>x.Id==currentCharacter.Id);
            var keepSlot=keep==null||currentSlot==null?null:keep.Slots.FirstOrDefault(x=>x.Variant==currentSlot.Variant);
            SelectCharacter(keep??characters.FirstOrDefault(c=>c.Slots.Any(s=>s.Edit!=null||s.Replacements.Count>0))??characters.FirstOrDefault(),keepSlot);
            ApplyPreviewSnapshot(D(state,"references"));
            RefreshViews();
        }
        // Characters and their slots: the backend's outfitSlots (1.5 model), or the appearance
        // kinds when a snapshot has none.
        void BuildCharacters(){
            var list=new List<CharacterItem>();var model=D(state,"outfitSlots");var rows=L(model,"characters").Cast<Dictionary<string,object>>().ToArray();
            if(rows.Length==0){
                foreach(var g in L(state,"outfitAppearances").Cast<Dictionary<string,object>>().GroupBy(d=>S(d,"id"))){
                    var c=new CharacterItem{Id=g.Key,Name=S(g.First(),"name")};
                    foreach(var d in g.OrderBy(d=>Rank(S(d,"kind"))))c.Slots.Add(new Slot{Key=g.Key+"/"+S(d,"variant"),Id=g.Key,Variant=S(d,"variant"),Skin=S(d,"skin"),Kind=S(d,"kind"),Role=RoleOf(S(d,"kind")),OutfitName=S(d,"outfit_name")});
                    list.Add(c);
                }
                // edits and replacements from library names (snapshot mode only)
                foreach(Dictionary<string,object> d in L(state,"assetMods")){
                    string name=S(d,"name"),skin=L(d,"targets").Cast<string>().Where(t=>t.StartsWith("outfit-skin:")).Select(t=>t.Substring(12)).FirstOrDefault();
                    var slot=list.SelectMany(c=>c.Slots).FirstOrDefault(s=>s.Skin==skin);if(slot==null)continue;
                    if(S(d,"kind")=="outfit"){var target=L(state,"outfitAppearances").Cast<Dictionary<string,object>>().FirstOrDefault(a=>S(a,"variant")=="pre_1_05_107004");slot.Replacements.Add(new Replacement{Name=name,Mode="outfit",DonorId=S(target,"id"),DonorVariant=S(target,"variant"),DonorSkin=S(target,"skin"),DonorSlot=S(target,"id")+"/"+S(target,"variant")});}
                    else slot.Edit=name;
                }
            }else foreach(var row in rows){
                var c=new CharacterItem{Id=S(row,"id"),Name=S(row,"name")};
                foreach(string role in new[]{"gameplay","dorm","donor"})foreach(Dictionary<string,object> d in L(row,role)){
                    var slot=new Slot{Key=S(d,"slot"),Id=S(d,"id"),Variant=S(d,"variant"),Skin=S(d,"skin"),Kind=S(d,"kind"),Role=S(d,"role"),OutfitName=S(d,"outfit_name"),Edit=String.IsNullOrEmpty(S(D(d,"edit"),"name"))?null:S(D(d,"edit"),"name")};
                    foreach(Dictionary<string,object> r in L(d,"replacements")){var donor=D(r,"donor");slot.Replacements.Add(new Replacement{Name=S(r,"name"),Mode=S(r,"mode"),DonorId=S(donor,"id"),DonorVariant=S(donor,"variant"),DonorSkin=S(donor,"skin"),DonorSlot=S(donor,"slot"),DonorEdit=String.IsNullOrEmpty(S(r,"donorEdit"))?null:S(r,"donorEdit")});}
                    c.Slots.Add(slot);
                }
                list.Add(c);
            }
            foreach(var c in list){var a=appearances.FirstOrDefault(x=>x.Id==c.Id);if(a!=null&&!String.IsNullOrEmpty(a.Name))c.Name=a.Name;foreach(var s in c.Slots){var own=Find(s.Id,s.Variant);if(own!=null&&!String.IsNullOrEmpty(own.OutfitName))s.OutfitName=own.OutfitName;if(String.IsNullOrEmpty(s.OutfitName))s.OutfitName="Outfit "+s.Number;}}
            characters=list.Where(c=>c.Slots.Count>0).OrderBy(c=>c.Name,StringComparer.CurrentCultureIgnoreCase).ToList();
        }
        static int Rank(string kind){return kind=="default"?0:kind=="alternate"?1:kind=="dorm"?2:kind=="dorm-special"?3:4;}
        static string RoleOf(string kind){return kind=="default"||kind=="alternate"?"gameplay":kind=="dorm"||kind=="dorm-special"?"dorm":"donor";}
        Appearance Find(string id,string variant){return appearances.FirstOrDefault(x=>x.Id==id&&x.Variant==variant);}
        Replacement Active(Slot slot){return slot==null?null:slot.Replacements.FirstOrDefault(r=>IsOn(r.Name));}
        Replacement ActiveOrFirst(Slot slot){return slot==null?null:slot.Replacements.FirstOrDefault(r=>on.Contains(r.Name))??slot.Replacements.FirstOrDefault();}
        // What the slot shows in the game with the current draft.
        Appearance Effective(Slot slot,out Replacement replacement){replacement=Active(slot);if(slot==null)return null;return replacement!=null?Find(replacement.DonorId,replacement.DonorVariant)??Find(slot.Id,slot.Variant):Find(slot.Id,slot.Variant);}
        static string RoleName(Slot s){return s.Role=="gameplay"?"Gameplay":s.Role=="dorm"?"Pajamas":"Extra appearance";}
        string Shown(Slot s,Replacement r){var a=r==null?null:Find(r.DonorId,r.DonorVariant);string who=a==null?(r==null?"":r.DonorId+" "+r.DonorSkin.Split('_').Last()):a.Id==s.Id?a.OutfitName+" "+a.Skin.Split('_').Last():a.Name+" "+a.Skin.Split('_').Last();return who+(UsesDonorEdit(r)?" (edited)":"");}
        void UpdateSummaries(){
            foreach(var c in characters){
                int gameplay=c.Slots.Count(s=>s.Role=="gameplay"),dorm=c.Slots.Count(s=>s.Role=="dorm"),active=c.Slots.Count(SlotActive);
                bool configured=c.Slots.Any(Configured),donor=c.Slots.Any(s=>DonorUsers(s.Edit).Count>0);
                c.Summary=gameplay+" outfit"+(gameplay==1?"":"s")+" · "+dorm+" pajamas";c.Portrait=PortraitOf(c.Id);
                c.Badge=configured&&charactersOff.Contains(c.Id)?"off":active>0?active+" on":donor?"donor":configured?"set up":"";
            }
        }
        void FilterCharacters(){
            var box=E<ListBox>("CharacterList");string q=E<TextBox>("CharacterSearch").Text??"";var keep=currentCharacter;bool was=filling;filling=true;
            box.ItemsSource=characters.Where(c=>c.Name.IndexOf(q,StringComparison.CurrentCultureIgnoreCase)>=0||c.Slots.Any(s=>s.OutfitName.IndexOf(q,StringComparison.CurrentCultureIgnoreCase)>=0)).ToArray();
            box.SelectedItem=keep!=null&&box.Items.Contains(keep)?keep:null;filling=was;
        }
        void SelectCharacter(CharacterItem c,Slot slot){
            currentCharacter=c;currentSlot=c==null?null:slot??c.Slots.FirstOrDefault(s=>Configured(s))??c.Slots.FirstOrDefault();
            var box=E<ListBox>("CharacterList");bool was=filling;filling=true;if(c!=null&&box.Items.Contains(c)){box.SelectedItem=c;box.ScrollIntoView(c);}filling=was;
            ShowSlot();
        }
        void SelectSlot(Slot slot){currentSlot=slot;ShowSlot();}
        object IconText(string icon,string text){
            var panel=new StackPanel{Orientation=Orientation.Horizontal};
            panel.Children.Add(new System.Windows.Shapes.Path{Data=(Geometry)Window.FindResource(icon),Style=(Style)Window.FindResource("Icon"),Width=14,Height=14,Margin=new Thickness(0,0,8,0)});
            panel.Children.Add(new TextBlock{Text=text,VerticalAlignment=VerticalAlignment.Center});return panel;
        }

        // ------------------------------------------------------------------ the Characters page
        // Essentials on the surface (character, outfit, original / edited / replaced, donor use);
        // identifiers and dependencies in the ⓘ details; switches, removal and resets in ⋯.
        void ShowSlot(){
            var slot=currentSlot;var c=currentCharacter;
            var sw=E<CheckBox>("SlotSwitch");var more=E<Button>("MoreButton");
            if(c==null||slot==null){Text("PreviewTitle","No character selected");Text("PreviewSubtitle","");E<Image>("PreviewImage").Source=null;E<Image>("TitlePortrait").Source=null;E<Image>("TitleOutfitIcon").Source=null;sw.Visibility=more.Visibility=Visibility.Collapsed;E<Border>("UsageChip").Visibility=Visibility.Collapsed;return;}
            Replacement repl;var shown=Effective(slot,out repl);var original=Find(slot.Id,slot.Variant);
            var configured=ActiveOrFirst(slot);bool editOn=IsOn(slot.Edit),off=charactersOff.Contains(c.Id)&&Configured(slot);
            Text("PreviewTitle",c.Name);
            Text("PreviewSubtitle",slot.OutfitName+"  ·  "+RoleName(slot)+" "+slot.Number+(repl!=null?"   →   "+Shown(slot,repl):""));E<TextBlock>("PreviewSubtitle").ToolTip=E<TextBlock>("PreviewSubtitle").Text;
            string chip=off?"Off in Play":repl!=null?"Replaced":editOn?"Edited":slot.Edit!=null&&Direct(slot)?"Edit saved · off":"Original";
            Text("StateChipText",chip);E<Border>("StateChip").Background=new SolidColorBrush(chip=="Original"?Color.FromRgb(36,52,74):off||chip.EndsWith("off")?Color.FromRgb(74,62,36):Color.FromRgb(30,74,90));
            var users=DonorUsers(slot.Edit);var usage=E<Border>("UsageChip");usage.Visibility=users.Count>0||(slot.Edit!=null&&!Direct(slot))?Visibility.Visible:Visibility.Collapsed;
            Text("UsageChipText",users.Count>0?(editOn?"Edit also used for ":"Edit used for ")+String.Join(", ",users):"Edit kept for replacements");
            bool back=E<CheckBox>("BackView").IsChecked==true;ImageSource image;
            string previewStatus;image=PreviewImage(EditShown(slot,repl),shown,back,out previewStatus);  // alpha.3: edited renders
            E<Image>("PreviewImage").Source=image;E<TextBlock>("PreviewPlaceholder").Visibility=image==null?Visibility.Visible:Visibility.Collapsed;
            Text("PreviewPlaceholder",previewStatus);
            E<Image>("TitlePortrait").Source=PortraitOf(c.Id);E<Image>("TitleOutfitIcon").Source=IconOf(slot.Variant,slot.Role);
            E<Image>("TitlePortrait").ToolTip=c.Name;E<Image>("TitleOutfitIcon").ToolTip=slot.OutfitName+" · "+RoleName(slot)+" "+slot.Number;
            var art=Find(c.Id,c.Slots[0].Variant);E<Image>("Backdrop").Source=art==null?null:Picture(art.Art);
            var editTarget=repl!=null?shown:original;bool editable=editTarget!=null&&S(editTarget.Data,"editable")!="False";
            E<Button>("EditButton").Content=IconText("IconEdit",!editable?"PREVIEW":repl!=null?"EDIT DONOR":"EDIT");
            E<Button>("EditButton").ToolTip=!editable?"This rig has no body controls: open a preview in Blender (E)":repl!=null?"Edit "+shown.Name+" · "+shown.OutfitName+" in Blender. Saving does not switch anything on (E)":"Edit this outfit in Blender. Saving keeps one edit per outfit (E)";
            // The switch controls what this slot shows: its replacement, otherwise its own edit.
            bool hasSwitch=configured!=null||(slot.Edit!=null&&Direct(slot));sw.Visibility=hasSwitch?Visibility.Visible:Visibility.Collapsed;
            bool was=filling;filling=true;sw.IsChecked=configured!=null?on.Contains(configured.Name):slot.Edit!=null&&on.Contains(slot.Edit);filling=was;
            sw.ToolTip=configured!=null?"Use this replacement in the game":"Use your edit of this outfit in the game";
            more.Visibility=slot.Edit!=null||slot.Replacements.Count>0?Visibility.Visible:Visibility.Collapsed;
            var details=new List<string>{c.Name+" ("+c.Id+") · "+RoleName(slot).ToLowerInvariant()+" "+slot.Number,"Model "+slot.Variant+" · "+slot.Skin};
            if(slot.Edit!=null)details.Add("Saved edit: "+slot.Edit+(on.Contains(slot.Edit)?" · on for "+c.Name:" · not on for "+c.Name)+(users.Count>0?" · used by "+String.Join(", ",users):""));
            foreach(var r in slot.Replacements){var donor=Find(r.DonorId,r.DonorVariant);var shared=L(D(D(state,"outfitSlots"),"sharedDonors"),r.DonorSlot).Cast<string>().Count()>1;
                details.Add("Replacement "+r.Name+(on.Contains(r.Name)?" (on)":" (off)")+": "+(donor==null?r.DonorId+" "+r.DonorSkin:donor.Name+" · "+donor.OutfitName+" · "+donor.Variant)+(r.DonorEdit!=null?" · look: "+UseOf(r)+" (donor edit "+r.DonorEdit+")":" · donor has no saved edit")+(shared?" · shared donor":""));
                var why=ConflictOf(r);if(why!=null)details.Add("⚠ "+why);}
            if(repl!=null&&UsesDonorEdit(repl)&&repl.DonorId!=slot.Id)details.Add("The donor's own outfit uses the same game files, so it also shows this edit in game.");
            var shownEdit=EditShown(slot,repl);if(shownEdit!=null&&D(D(state,"editPreviews"),"failed").ContainsKey(shownEdit))details.Add("Edited preview: "+S(D(D(state,"editPreviews"),"failed"),shownEdit));
            E<Button>("InfoButton").ToolTip=new ToolTip{Content=new TextBlock{Text=String.Join("\n",details),TextWrapping=TextWrapping.Wrap,LineHeight=19}};
        }
        void ToggleSlot(bool value){
            if(filling||currentSlot==null)return;var r=ActiveOrFirst(currentSlot);
            if(r!=null)SetOn(r.Name,value);else if(currentSlot.Edit!=null)SetOn(currentSlot.Edit,value);
            if(value&&currentCharacter!=null&&charactersOff.Contains(currentCharacter.Id))Log(currentCharacter.Name+" is switched off in Play; this choice applies when you switch "+currentCharacter.Name+" back on.");
        }
        MenuItem Item(string header,Action action,bool? check=null,bool enabled=true){var m=new MenuItem{Header=header,IsEnabled=enabled&&!busy};if(check.HasValue){m.IsCheckable=true;m.IsChecked=check.Value;}m.Click+=(s,e)=>action();return m;}
        void ShowMenu(ContextMenu menu,FrameworkElement target){menu.PlacementTarget=target;menu.Placement=PlacementMode.Bottom;menu.IsOpen=true;}
        void ShowMoreMenu(){
            var slot=currentSlot;var c=currentCharacter;if(slot==null||c==null)return;var menu=new ContextMenu();
            foreach(var r in slot.Replacements){var x=r;
                menu.Items.Add(Item("Use replacement → "+Shown(slot,x).Replace(" (edited)",""),()=>SetOn(x.Name,!on.Contains(x.Name)),on.Contains(x.Name)));
                if(x.DonorEdit!=null){menu.Items.Add(Item("    Original look",()=>SetDonorUse(x.Name,"original"),UseOf(x)=="original"));menu.Items.Add(Item("    Edited look",()=>SetDonorUse(x.Name,"edited"),UseOf(x)=="edited"));}
                menu.Items.Add(Item("Remove this replacement…",async()=>await Run("library-remove",new Dictionary<string,object>{{"kind","asset"},{"name",x.Name}})));
            }
            if(slot.Edit!=null){if(menu.Items.Count>0)menu.Items.Add(new Separator());
                menu.Items.Add(Item("Use my edit for "+c.Name+"'s own outfit",()=>SetOn(slot.Edit,!on.Contains(slot.Edit)),on.Contains(slot.Edit)));
                menu.Items.Add(Item("Reset to original…",async()=>await Run("edit-reset",new Dictionary<string,object>{{"id",slot.Id},{"skin",slot.Skin}})));}
            menu.Items.Add(new Separator());menu.Items.Add(Item("Show in Play",()=>{expanded.Add(c.Id);Navigate("Play");BuildPlayList();}));
            ShowMenu(menu,E<Button>("MoreButton"));
        }
        void ShowOutfitMenu(){
            if(currentCharacter==null)return;var menu=new ContextMenu();
            foreach(string role in new[]{"gameplay","dorm","donor"}){
                var slots=currentCharacter.Slots.Where(s=>s.Role==role).ToArray();if(slots.Length==0)continue;
                if(menu.Items.Count>0)menu.Items.Add(new Separator());
                menu.Items.Add(new MenuItem{Header=role=="gameplay"?"GAMEPLAY":role=="dorm"?"PAJAMAS":"EXTRA APPEARANCES",IsEnabled=false,FontSize=10.5,ToolTip=role=="donor"?"Not wearable in the game: editable and usable as a replacement":null});
                foreach(var slot in slots){var s=slot;Replacement r;Effective(s,out r);string tag=r!=null?"replaced":IsOn(s.Edit)?"edited":"";
                    var head=new StackPanel{Orientation=Orientation.Horizontal};head.Children.Add(Rounded(IconOf(s.Variant,s.Role),30,6,null));
                    var words=new StackPanel{Margin=new Thickness(10,0,0,0),VerticalAlignment=VerticalAlignment.Center};words.Children.Add(new TextBlock{Text=s.OutfitName,MaxWidth=260,TextTrimming=TextTrimming.CharacterEllipsis});
                    words.Children.Add(new TextBlock{Text=s.Number+(tag.Length>0?"  ·  "+tag:""),FontSize=11,Foreground=new SolidColorBrush(Color.FromRgb(143,168,193))});head.Children.Add(words);
                    var item=Item("",()=>SelectSlot(s),s==currentSlot);item.Header=head;item.ToolTip=s.OutfitName+" · "+RoleName(s)+" "+s.Number+" · "+s.Variant;menu.Items.Add(item);}
            }
            if(menuShot!=null){ShotMenu(menu,menuShot);return;}
            ShowMenu(menu,E<Button>("OutfitButton"));
        }
        async Task EditCurrent(){
            if(currentSlot==null)return;Replacement repl;var target=Effective(currentSlot,out repl);if(repl==null)target=Find(currentSlot.Id,currentSlot.Variant);if(target==null)return;
            if(S(target.Data,"editState")=="choose"){var item=PendingDuplicate(target);if(item!=null)await ChooseDuplicate(item);return;}
            await Run("edit",new Dictionary<string,object>{{"id",target.Id},{"skin",target.Skin},{"variant",target.Variant??""}});
        }
        // Appearances that can be shown in this slot: the character's own other outfits (the
        // backend's verified pairs) or another character's appearance the slot accepts.
        List<Appearance> ReplacementChoices(Slot slot,string donorId){
            var result=new List<Appearance>();var original=Find(slot.Id,slot.Variant);if(original==null)return result;
            foreach(var target in appearances.Where(a=>a.Id==donorId&&!(a.Id==slot.Id&&a.Variant==slot.Variant))){
                bool ok=target.Id==slot.Id?L(state,"outfits").Cast<Dictionary<string,object>>().Any(x=>S(x,"id")==slot.Id&&S(x,"source_variant")==slot.Variant&&S(x,"target_variant")==target.Variant)
                                          :L(original.Data,"replacement_targets").Cast<string>().Contains(target.Variant);
                if(ok)result.Add(target);
            }
            return result.OrderBy(a=>Rank(a.Kind)).ThenBy(a=>a.Skin).ToList();
        }
        List<CharacterItem> DonorCharacters(Slot slot){return characters.Where(c=>ReplacementChoices(slot,c.Id).Count>0).OrderBy(c=>c.Id==slot.Id?0:1).ThenBy(c=>c.Name).ToList();}
        sealed class Choice {public Appearance A{get;set;}public string Label{get;set;}public ImageSource Icon{get;set;}public string Details{get;set;}public override string ToString(){return Label;}}
        static bool HasSavedEdit(Appearance a){return a!=null&&!String.IsNullOrEmpty(S(a.Data,"savedEdit"));}
        public string dialogShot,dialogPreset;
        // Replace: "Same character" (another outfit of this character) or "Other character" (a searchable
        // donor, its appearance and preview), then Original or Edited look. Only this slot changes.
        async Task ReplaceCurrent(){
            var slot=currentSlot;var owner=currentCharacter;if(slot==null||owner==null)return;
            var same=ReplacementChoices(slot,slot.Id);var others=DonorCharacters(slot).Where(c=>c.Id!=slot.Id).ToList();
            if(same.Count==0&&others.Count==0){MessageBox.Show(Window,"No compatible appearance is available for this outfit.","LUK.GG Studio");return;}
            var current=ActiveOrFirst(slot);
            var grid=new Grid{Margin=new Thickness(22,18,22,18)};foreach(var w in new[]{220.0,12,250,14,250})grid.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(w)});
            foreach(var h in new[]{-1.0,-1,360,-1})grid.RowDefinitions.Add(new RowDefinition{Height=h<0?GridLength.Auto:new GridLength(h)});
            var head=new StackPanel{Margin=new Thickness(0,0,0,12)};Grid.SetColumnSpan(head,5);grid.Children.Add(head);
            head.Children.Add(new TextBlock{Text="Replace "+owner.Name+" · "+slot.OutfitName,FontFamily=new FontFamily("Palatino Linotype"),FontSize=20,Foreground=new SolidColorBrush(Color.FromRgb(246,238,220)),TextTrimming=TextTrimming.CharacterEllipsis});
            head.Children.Add(new TextBlock{Text=RoleName(slot)+" "+slot.Number+" only. Skills, voice and story stay with "+owner.Name+".",Style=(Style)Window.FindResource("Hint"),FontSize=12,Margin=new Thickness(0,4,0,0)});
            var modes=new StackPanel{Orientation=Orientation.Horizontal,Margin=new Thickness(0,0,0,12)};var modeBox=new Border{Background=new SolidColorBrush(Color.FromRgb(14,24,40)),CornerRadius=new CornerRadius(8),HorizontalAlignment=HorizontalAlignment.Left,Child=modes};Grid.SetRow(modeBox,1);Grid.SetColumnSpan(modeBox,5);grid.Children.Add(modeBox);
            string group="mode"+Guid.NewGuid().ToString("N");
            var sameMode=new RadioButton{GroupName=group,Style=(Style)Window.FindResource("Segment"),Content=IconText("IconOutfit","Same character"),IsEnabled=same.Count>0,ToolTip=same.Count>0?"Another outfit of "+owner.Name:"No other compatible outfit of "+owner.Name};
            var otherMode=new RadioButton{GroupName=group,Style=(Style)Window.FindResource("Segment"),Content=IconText("IconCharacters","Other character"),IsEnabled=others.Count>0,ToolTip=others.Count>0?others.Count+" compatible characters":"No compatible character for this outfit"};
            modes.Children.Add(sameMode);modes.Children.Add(otherMode);
            var left=new Grid();left.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});left.RowDefinitions.Add(new RowDefinition());Grid.SetRow(left,2);grid.Children.Add(left);
            var search=new TextBox{Tag="Search characters",Height=34,Padding=new Thickness(10,0,10,0),Margin=new Thickness(0,0,0,8)};AutomationProperties.SetName(search,"Search donor characters");left.Children.Add(search);
            var who=new ListBox{ItemTemplate=(DataTemplate)Window.FindResource("IconRow"),Background=new SolidColorBrush(Color.FromRgb(14,24,40)),Padding=new Thickness(4)};AutomationProperties.SetName(who,"Donor character");Grid.SetRow(who,1);left.Children.Add(who);
            var what=new ListBox{ItemTemplate=(DataTemplate)Window.FindResource("IconRow"),Background=new SolidColorBrush(Color.FromRgb(14,24,40)),Padding=new Thickness(4)};AutomationProperties.SetName(what,"Donor appearance");Grid.SetRow(what,2);Grid.SetColumn(what,2);grid.Children.Add(what);
            var right=new Grid();right.RowDefinitions.Add(new RowDefinition());right.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});Grid.SetRow(right,2);Grid.SetColumn(right,4);grid.Children.Add(right);
            var pictureBox=new Border{Background=new SolidColorBrush(Color.FromRgb(13,24,41)),CornerRadius=new CornerRadius(8)};var picture=new Image{Stretch=Stretch.Uniform,Margin=new Thickness(6)};AutomationProperties.SetName(picture,"Donor preview");
            var pictureStatus=new TextBlock{Style=(Style)Window.FindResource("Hint"),TextAlignment=TextAlignment.Center,HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(20)};
            var pictureGrid=new Grid();pictureGrid.Children.Add(picture);pictureGrid.Children.Add(pictureStatus);pictureBox.Child=pictureGrid;right.Children.Add(pictureBox);
            var lookPanel=new StackPanel{Margin=new Thickness(0,10,0,0)};Grid.SetRow(lookPanel,1);right.Children.Add(lookPanel);
            var looks=new StackPanel{Orientation=Orientation.Horizontal};var lookBox=new Border{Background=new SolidColorBrush(Color.FromRgb(14,24,40)),CornerRadius=new CornerRadius(8),HorizontalAlignment=HorizontalAlignment.Left,Child=looks};lookPanel.Children.Add(lookBox);
            string lookGroup="look"+Guid.NewGuid().ToString("N");
            var originalLook=new RadioButton{GroupName=lookGroup,Style=(Style)Window.FindResource("Segment"),Content="Original",IsChecked=true,ToolTip="The donor appearance as in the game"};
            var editedLook=new RadioButton{GroupName=lookGroup,Style=(Style)Window.FindResource("Segment"),Content=IconText("IconEdit","Edited"),ToolTip="The donor appearance with its saved Blender edit"};
            looks.Children.Add(originalLook);looks.Children.Add(editedLook);
            var lookNote=new TextBlock{Style=(Style)Window.FindResource("Hint"),FontSize=11,LineHeight=16,Margin=new Thickness(2,6,0,0)};lookPanel.Children.Add(lookNote);
            var buttons=new StackPanel{Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right,Margin=new Thickness(0,16,0,0)};Grid.SetRow(buttons,3);Grid.SetColumnSpan(buttons,5);grid.Children.Add(buttons);
            var cancel=new Button{Content="Cancel",Style=(Style)Window.FindResource("Quiet"),Margin=new Thickness(0,0,8,0),IsCancel=true};var use=new Button{Content=IconText("IconReplace","Replace"),Style=(Style)Window.FindResource("Primary"),IsDefault=true,IsEnabled=false};
            buttons.Children.Add(cancel);buttons.Children.Add(use);
            Action updateLook=()=>{var ch=what.SelectedItem as Choice;var a=ch==null?null:ch.A;bool editAvailable=HasSavedEdit(a);editedLook.IsEnabled=editAvailable;if(!editAvailable)originalLook.IsChecked=true;
                lookNote.Text=a==null?"":!editAvailable?"No saved edit for this appearance.":editedLook.IsChecked==true&&a.Id!=slot.Id?a.Name+"'s own outfit shares these files and shows the edit too.":"";};
            Action fillWhat=()=>{
                CharacterItem donor=sameMode.IsChecked==true?characters.FirstOrDefault(x=>x.Id==slot.Id):who.SelectedItem as CharacterItem;
                var list=donor==null?new List<Choice>():ReplacementChoices(slot,donor.Id).Select(a=>new Choice{A=a,Label=a.OutfitName+" · "+a.Skin.Split('_').Last()+(HasSavedEdit(a)?"  ✎":""),Icon=IconOf(a.Variant,RoleOf(a.Kind)),Details=a.Name+" · "+a.OutfitName+" · "+RoleOf(a.Kind)+" "+a.Skin.Split('_').Last()+(HasSavedEdit(a)?" · has a saved edit":"")}).ToList();
                what.ItemsSource=list;what.SelectedItem=list.FirstOrDefault(x=>current!=null&&x.A.Variant==current.DonorVariant&&x.A.Id==current.DonorId)??list.FirstOrDefault();
            };
            Action filterWho=()=>{string q=search.Text??"";var keep=who.SelectedItem;var list=others.Where(c=>c.Name.IndexOf(q,StringComparison.CurrentCultureIgnoreCase)>=0).ToList();who.ItemsSource=list;who.SelectedItem=keep!=null&&list.Contains(keep)?keep:list.FirstOrDefault();};
            // Same character: the outfit list takes the character list's place (no empty column).
            Action showMode=()=>{bool other=otherMode.IsChecked==true;left.Visibility=other?Visibility.Visible:Visibility.Collapsed;Grid.SetColumn(what,other?2:0);Grid.SetColumnSpan(what,other?1:3);fillWhat();};
            sameMode.Checked+=(s,e)=>showMode();otherMode.Checked+=(s,e)=>showMode();search.TextChanged+=(s,e)=>filterWho();
            who.SelectionChanged+=(s,e)=>{if(otherMode.IsChecked==true)fillWhat();};
            // the preview matches the chosen look: the original reference or the edit's own render (alpha.3)
            Action updatePicture=()=>{var ch=what.SelectedItem as Choice;if(ch==null){picture.Source=null;pictureStatus.Text="";return;}
                string edit=editedLook.IsChecked==true&&HasSavedEdit(ch.A)?S(ch.A.Data,"savedEdit"):null;string status;
                picture.Source=PreviewImage(edit,ch.A,false,out status);pictureStatus.Text=picture.Source==null?status:"";};
            what.SelectionChanged+=(s,e)=>{var ch=what.SelectedItem as Choice;use.IsEnabled=ch!=null;updateLook();updatePicture();};
            originalLook.Checked+=(s,e)=>{updateLook();updatePicture();};editedLook.Checked+=(s,e)=>{updateLook();updatePicture();};
            filterWho();
            bool startOther=current!=null?current.DonorId!=slot.Id&&others.Count>0:same.Count==0;
            if(dialogPreset!=null){var parts=dialogPreset.Split(':');startOther=parts[0]=="other";var preset=others.FirstOrDefault(x=>parts.Length>1&&x.Id==parts[1]);if(preset!=null)who.SelectedItem=preset;}
            else if(current!=null){var c0=others.FirstOrDefault(x=>x.Id==current.DonorId);if(c0!=null)who.SelectedItem=c0;}
            if(startOther)otherMode.IsChecked=true;else sameMode.IsChecked=true;
            if(current!=null&&UsesDonorEdit(current))editedLook.IsChecked=true;
            if(dialogPreset!=null&&dialogPreset.EndsWith(":edited")&&editedLook.IsEnabled)editedLook.IsChecked=true;
            updateLook();
            updatePicture();
            var dialog=Dialog("Replace outfit",grid);dialog.Width=850;cancel.Click+=(s,e)=>dialog.DialogResult=false;use.Click+=(s,e)=>dialog.DialogResult=true;
            if(dialogShot!=null){Shot(dialog,dialogShot);return;}
            previewChanged=updatePicture;bool accepted;try{accepted=dialog.ShowDialog()==true;}finally{previewChanged=null;}
            if(!accepted)return;var chosenRow=what.SelectedItem as Choice;if(chosenRow==null)return;var chosen=chosenRow.A;string look=editedLook.IsChecked==true&&HasSavedEdit(chosen)?"edited":"original";
            var request=new Dictionary<string,object>{{"id",slot.Id},{"skin",chosen.Skin},{"source_variant",slot.Variant},{"variant",chosen.Variant},{"target_id",chosen.Id==slot.Id?"":chosen.Id}};
            if(current!=null)request["replace_name"]=current.Name;
            request["donorUse"]=look;  // saved with the replacement (Codex review)
            bool editWasOn=slot.Edit!=null&&on.Contains(slot.Edit);string slotKey=slot.Key;
            if(!await Run("outfit-create",request))return;
            var refreshed=currentCharacter==null?null:currentCharacter.Slots.FirstOrDefault(s=>s.Key==slotKey);
            var added=refreshed==null?null:refreshed.Replacements.FirstOrDefault(r=>r.DonorVariant==chosen.Variant&&r.DonorId==chosen.Id);
            if(added!=null){donorUse[added.Name]=look;SetOn(added.Name,true);SelectSlot(refreshed);}
            Log((editWasOn?"Replacement on; this outfit's own edit is kept but switched off. ":"Replacement on. ")+"Prepare before your next game.");
        }

        // ------------------------------------------------------------------ the Play page
        // alpha.3: compact cards in responsive columns (one at narrow widths, up to four on wide
        // screens). Cards go round-robin into columns, so expanding one only moves the cards below it
        // in its own column; collapsed by default. A donor used only by a replacement is chosen in
        // that replacement's row (Original / Edited), not listed itself.
        const double CardMin=330,CardMax=460,CardGap=12;
        int playColumns;double playCardWidth;
        int PlayColumns(double width){return Math.Max(1,Math.Min(4,(int)Math.Floor((width+CardGap)/(CardMin+CardGap))));}
        // alpha.5: never more columns than cards, so a few cards use their full width (still 1-4 columns)
        int EffectiveColumns(double width){int cards=characters.Count(c=>c.Slots.Any(Configured))+library.Values.Count(x=>String.IsNullOrEmpty(x.Owner));return Math.Max(1,Math.Min(PlayColumns(width),Math.Max(1,cards)));}
        void BuildPlayList(){
            var grid=E<Grid>("PlayList");grid.Children.Clear();grid.ColumnDefinitions.Clear();
            var scroll=E<ScrollViewer>("PlayScroll");
            // before the first layout pass: the window width minus the sidebar, margins and padding
            var content=Window.Content as FrameworkElement;double windowWidth=content!=null&&content.ActualWidth>0?content.ActualWidth:(Double.IsNaN(Window.Width)?1280:Window.Width);
            double width=scroll.ViewportWidth>0?scroll.ViewportWidth:Math.Max(windowWidth-190-52-34,CardMin);
            playColumns=EffectiveColumns(width);playCardWidth=Math.Min(CardMax,(width-CardGap*(playColumns-1))/playColumns);
            var columns=new List<StackPanel>();
            for(int i=0;i<playColumns;i++){grid.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(playCardWidth+(i<playColumns-1?CardGap:0))});var column=new StackPanel{Margin=new Thickness(0,0,i<playColumns-1?CardGap:0,0)};Grid.SetColumn(column,i);grid.Children.Add(column);columns.Add(column);}
            var used=characters.Where(c=>c.Slots.Any(Configured)).ToArray();
            var cards=used.Select(c=>(FrameworkElement)CharacterCard(c)).ToList();
            var others=library.Values.Where(x=>String.IsNullOrEmpty(x.Owner)).ToArray();
            foreach(var entry in others){var box=new Border{Style=(Style)Window.FindResource("Card"),Padding=new Thickness(12,8,12,8),Margin=new Thickness(0,0,0,CardGap)};box.Child=EntryRow(entry.Name,String.IsNullOrEmpty(entry.Display)?entry.Name.Replace('_',' '):entry.Display,"",null,null);cards.Add(box);}
            for(int i=0;i<cards.Count;i++){KeyboardNavigation.SetTabIndex(cards[i],i);KeyboardNavigation.SetTabNavigation(cards[i],KeyboardNavigationMode.Local);columns[i%playColumns].Children.Add(cards[i]);}
            E<TextBlock>("PlayEmpty").Visibility=cards.Count==0?Visibility.Visible:Visibility.Collapsed;
            E<TextBlock>("PlayEmpty").Text=RecoveryNote()!=null&&cards.Count==0?"Recovery needed. Your saved choices are kept and will reappear once game files are repaired."+Environment.NewLine+Environment.NewLine+RecoveryNote():"Nothing set up yet. Edit or replace an outfit in Characters.";
            int changes=used.Where(c=>!charactersOff.Contains(c.Id)).Sum(c=>c.Slots.Count(SlotActive))+others.Count(x=>IsOn(x.Name));
            Text("SelectionCount",used.Length==0?"":used.Length+" character"+(used.Length==1?"":"s")+"  ·  "+(changes==0?"nothing on":changes+" change"+(changes==1?"":"s")+" on"));
            grid.IsEnabled=!busy;UpdateStart();
        }
        // alpha.5: the card header says what is set up, in counts; CardDetail is its tooltip.
        string CardSummary(CharacterItem c){
            if(charactersOff.Contains(c.Id))return "Switched off · choices kept";
            int edits=c.Slots.Where(Configured).Count(s=>Active(s)==null&&Direct(s)&&IsOn(s.Edit)),swaps=c.Slots.Where(Configured).Count(s=>Active(s)!=null);
            var parts=new List<string>();
            if(edits>0)parts.Add(edits+" saved edit"+(edits==1?"":"s"));
            if(swaps>0)parts.Add(swaps+" replacement"+(swaps==1?"":"s"));
            return parts.Count==0?"Nothing switched on":String.Join(" · ",parts);
        }
        string CardDetail(CharacterItem c){
            var parts=new List<string>();
            foreach(var s in c.Slots.Where(Configured)){string pre=(s.Role=="dorm"?"Pajamas ":"")+s.Number;
                if(Active(s)!=null)parts.Add(pre+" → "+Shown(s,Active(s)));else if(Direct(s)&&IsOn(s.Edit))parts.Add(pre+" edited");}
            if(charactersOff.Contains(c.Id))return "Switched off · choices kept";
            return parts.Count==0?"Nothing switched on":String.Join("  ·  ",parts);
        }
        static Border Rounded(ImageSource source,double size,double radius,string tip){
            var image=new Image{Source=source,Stretch=Stretch.UniformToFill};RenderOptions.SetBitmapScalingMode(image,BitmapScalingMode.HighQuality);
            if(radius>=size/2)image.Clip=new EllipseGeometry(new Point(size/2,size/2),size/2,size/2);
            return new Border{Width=size,Height=size,CornerRadius=new CornerRadius(radius),ClipToBounds=true,Background=new SolidColorBrush(Color.FromRgb(19,35,58)),Child=image,ToolTip=tip,VerticalAlignment=VerticalAlignment.Center};
        }
        UIElement CharacterCard(CharacterItem c){
            bool off=charactersOff.Contains(c.Id),open=expanded.Contains(c.Id);
            var card=new Border{Style=(Style)Window.FindResource("Card"),Padding=new Thickness(12,10,10,10),Margin=new Thickness(0,0,0,CardGap),Background=new SolidColorBrush(Color.FromArgb(230,20,32,52))};
            var outer=new StackPanel();card.Child=outer;
            var head=new Grid();foreach(var w in new[]{-2.0,-1,-2,-2}){head.ColumnDefinitions.Add(new ColumnDefinition{Width=w==-1?new GridLength(1,GridUnitType.Star):GridLength.Auto});}
            head.Children.Add(Rounded(PortraitOf(c.Id),40,20,c.Name));
            var text=new StackPanel{VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(10,0,10,0)};Grid.SetColumn(text,1);head.Children.Add(text);
            text.Children.Add(new TextBlock{Text=c.Name,FontWeight=FontWeights.SemiBold,FontSize=14,Foreground=Brushes.White,TextTrimming=TextTrimming.CharacterEllipsis,ToolTip=c.Name});
            var summary=CardSummary(c);
            text.Children.Add(new TextBlock{Text=summary,ToolTip=CardDetail(c),Foreground=new SolidColorBrush(off?Color.FromRgb(232,199,122):Color.FromRgb(150,172,196)),FontSize=11.5,Margin=new Thickness(0,2,0,0),TextTrimming=TextTrimming.CharacterEllipsis});
            var master=new CheckBox{IsChecked=!off,Margin=new Thickness(0)};AutomationProperties.SetName(master,"Use "+c.Name+"'s changes");master.ToolTip="All of "+c.Name+"'s changes on or off. Your individual choices are kept.";
            master.Click+=(s,e)=>SetCharacter(c.Id,master.IsChecked==true);Grid.SetColumn(master,2);head.Children.Add(master);
            var toggle=new Button{Content=open?"▴":"▾",Style=(Style)Window.FindResource("IconButton"),Padding=new Thickness(9,3,9,3),Margin=new Thickness(8,0,0,0),VerticalAlignment=VerticalAlignment.Center,ToolTip=open?"Hide outfits":"Show outfits"};AutomationProperties.SetName(toggle,(open?"Collapse ":"Expand ")+c.Name);
            toggle.Click+=(s,e)=>{if(expanded.Contains(c.Id))expanded.Remove(c.Id);else expanded.Add(c.Id);BuildPlayList();};Grid.SetColumn(toggle,3);head.Children.Add(toggle);
            outer.Children.Add(head);
            if(open){
                var details=new StackPanel{Margin=new Thickness(0,10,0,0),Opacity=off?0.6:1};outer.Children.Add(details);
                foreach(string role in new[]{"gameplay","dorm","donor"})foreach(var slot in c.Slots.Where(s=>s.Role==role&&Configured(s))){
                    var s=slot;
                    // alpha.4: every row names its own target outfit; a direct edit keeps its own row
                    // beside any replacement of the same slot.
                    if(Direct(s)){var users=DonorUsers(s.Edit);string note=users.Count>0?"Also used for "+String.Join(", ",users)+". Switch this off to keep it only there.":s.Replacements.Any(r=>on.Contains(r.Name))&&on.Contains(s.Edit)?"Hidden while this outfit's replacement is on.":"";
                        details.Children.Add(SlotRow(c,s,null,note));}
                    foreach(var r in s.Replacements)details.Children.Add(ReplacementRow(c,s,r));
                }
            }
            return card;
        }
        // A small full-body thumbnail of what the row shows (the edited render when it uses an edit).
        FrameworkElement Thumb(string edit,Appearance a){
            string status;var source=PreviewImage(edit,a,false,out status);
            var image=new Image{Source=source,Stretch=Stretch.Uniform,Width=24,Height=32};RenderOptions.SetBitmapScalingMode(image,BitmapScalingMode.HighQuality);
            return new Border{Width=26,Height=34,Margin=new Thickness(0,0,6,0),Background=new SolidColorBrush(Color.FromRgb(13,24,41)),CornerRadius=new CornerRadius(4),Child=image,ToolTip=source==null?status:null,VerticalAlignment=VerticalAlignment.Center};
        }
        UIElement ReplacementRow(CharacterItem c,Slot s,Replacement r){
            string chain=characters.SelectMany(x=>x.Slots).Any(x=>x.Key==r.DonorSlot&&Active(x)!=null)&&IsOn(r.Name)?"The donor outfit is itself replaced; Prepare refuses chained replacements.":"";
            return SlotRow(c,s,r,(ConflictOf(r)??"")+chain);
        }
        static string KindLabel(Slot s){
            switch(s.Kind){case "default":return "Default outfit";case "alternate":return "Alternate outfit";case "dorm":return "Standard pajamas";case "dorm-special":return "Named pajamas";default:return s.Role=="donor"?"Extra appearance":"";}
        }
        // Target identity for rows, menus and accessibility names: "<outfit> · Gameplay 018".
        static string TargetName(Slot s){return s.OutfitName+" · "+RoleName(s)+" "+s.Number;}
        string DonorText(Slot s,Replacement r){return Shown(s,r).Replace(" (edited)","");}
        // alpha.5: the donor in a few words (character for another character, outfit for the same one);
        // the full identity with outfit number is the tooltip.
        string DonorName(Slot s,Replacement r){var a=Find(r.DonorId,r.DonorVariant);return a==null?r.DonorId:a.Id==s.Id?a.OutfitName:a.Name;}
        string DonorTip(Slot s,Replacement r){var a=Find(r.DonorId,r.DonorVariant);return a==null?DonorText(s,r):a.Name+" · "+a.OutfitName+" · "+a.Skin.Split('_').Last()+(UsesDonorEdit(r)?" · saved edit":"");}
        // Donor artwork: the exact donor outfit icon, else the donor's portrait, else Studio's glyph.
        ImageSource DonorIcon(Replacement r){
            var a=Find(r.DonorId,r.DonorVariant);
            return (ImageSource)Cached(S(D(D(state,"artwork"),"appearances"),r.DonorVariant))??(ImageSource)Cached(S(D(D(state,"artwork"),"characters"),r.DonorId))
                ??Glyph(a!=null&&(a.Kind=="dorm"||a.Kind=="dorm-special")?"IconPajamas":"IconOutfit");
        }
        // alpha.4 Play row: [target icon] [target outfit / slot · kind] [->] [donor / Original|Edited]
        // ... [switch] [menu]. Narrow cards move the donor to a second line; controls stay right-aligned.
        // Only the switch toggles (alpha.3 hit-testing); no full-body thumbnails.
        FrameworkElement SlotRow(CharacterItem owner,Slot s,Replacement r,string note){
            string name=r==null?s.Edit:r.Name;bool wide=playCardWidth>=400;
            string target=TargetName(s),kind=KindLabel(s);
            string describe=r==null?target+" · saved edit":target+" replaced by "+DonorText(s,r)+(UsesDonorEdit(r)?" (edited)":" (original)");
            var row=new Grid{Margin=new Thickness(0,4,0,4)};
            foreach(var w in new[]{0,1,0,0,0,0})row.ColumnDefinitions.Add(new ColumnDefinition{Width=w==1?new GridLength(1,GridUnitType.Star):GridLength.Auto});
            var icon=Rounded(IconOf(s.Variant,s.Role),30,6,target);icon.VerticalAlignment=VerticalAlignment.Top;icon.Margin=new Thickness(0,1,8,0);row.Children.Add(icon);
            var who=new StackPanel{VerticalAlignment=VerticalAlignment.Center,MinWidth=0};Grid.SetColumn(who,1);if(!wide)Grid.SetColumnSpan(who,3);row.Children.Add(who);
            string full=target+(String.IsNullOrEmpty(kind)||kind==s.OutfitName?"":" · "+kind);
            who.Children.Add(new TextBlock{Text=s.OutfitName,ToolTip=full,Foreground=new SolidColorBrush(Color.FromRgb(226,236,246)),FontSize=12.5,TextWrapping=TextWrapping.Wrap,TextTrimming=TextTrimming.CharacterEllipsis,MaxHeight=54});
            // alpha.5: a short kind only ("Alternate outfit", "Named pajamas"); slot numbers are in the tooltip.
            if(!String.IsNullOrEmpty(kind)&&kind!=s.OutfitName)who.Children.Add(new TextBlock{Text=kind,ToolTip=full,Style=(Style)Window.FindResource("Label"),Margin=new Thickness(0,1,0,0),TextWrapping=TextWrapping.Wrap});
            var donor=new StackPanel{VerticalAlignment=VerticalAlignment.Center,MinWidth=0};
            var donorBox=new DockPanel{VerticalAlignment=VerticalAlignment.Center,MinWidth=wide?120:0,MaxWidth=wide?180:double.PositiveInfinity,LastChildFill=true};
            if(r!=null){var art=Rounded(DonorIcon(r),26,6,DonorTip(s,r));art.VerticalAlignment=VerticalAlignment.Top;art.Margin=new Thickness(0,1,7,0);DockPanel.SetDock(art,Dock.Left);donorBox.Children.Add(art);}
            donorBox.Children.Add(donor);
            if(r==null){
                donor.Children.Add(new Border{Background=new SolidColorBrush(Color.FromRgb(24,52,72)),CornerRadius=new CornerRadius(6),Padding=new Thickness(8,2,8,2),HorizontalAlignment=HorizontalAlignment.Left,ToolTip="Your saved Blender edit of this exact outfit",
                    Child=new TextBlock{Text="Saved edit",FontSize=11.5,Foreground=new SolidColorBrush(Color.FromRgb(140,214,230))}});
            }else{
                string d=DonorName(s,r);
                donor.Children.Add(new TextBlock{Text=d,ToolTip=DonorTip(s,r),Foreground=new SolidColorBrush(Color.FromRgb(217,230,244)),FontSize=12.5,TextWrapping=TextWrapping.Wrap,TextTrimming=TextTrimming.CharacterEllipsis,MaxHeight=36});
                if(r.DonorEdit!=null){
                    var looks=new StackPanel{Orientation=Orientation.Horizontal};
                    donor.Children.Add(new Border{Background=new SolidColorBrush(Color.FromRgb(14,24,40)),CornerRadius=new CornerRadius(7),HorizontalAlignment=HorizontalAlignment.Left,Margin=new Thickness(0,3,0,0),Child=looks});
                    string group="look"+r.Name;
                    foreach(var pair in new[]{new[]{"original","Original"},new[]{"edited","Edited"}}){var value=pair[0];
                        var b=new RadioButton{GroupName=group,Style=(Style)Window.FindResource("Segment"),Content=pair[1],Padding=new Thickness(9,2,9,2),FontSize=11,IsChecked=UseOf(r)==value,ToolTip=value=="edited"?"Show the donor with its saved edit":"Show the donor as in the game"};
                        AutomationProperties.SetName(b,pair[1]+" donor look: "+describe);b.Checked+=(o,e)=>{if(UseOf(r)!=value)SetDonorUse(r.Name,value);};looks.Children.Add(b);}
                }else donor.Children.Add(new TextBlock{Text="Original",Style=(Style)Window.FindResource("Label"),Margin=new Thickness(0,1,0,0)});
            }
            if(wide){
                var arrow=new TextBlock{Text="\u2192",Foreground=new SolidColorBrush(Color.FromRgb(121,148,178)),FontSize=14,Margin=new Thickness(8,0,8,0),VerticalAlignment=VerticalAlignment.Center,Visibility=r==null?Visibility.Hidden:Visibility.Visible};
                Grid.SetColumn(arrow,2);row.Children.Add(arrow);Grid.SetColumn(donorBox,3);row.Children.Add(donorBox);
            }else{
                donorBox.Margin=new Thickness(0,4,0,0);
                if(r!=null){var line=new DockPanel();var a=new TextBlock{Text="\u2192 ",Foreground=new SolidColorBrush(Color.FromRgb(121,148,178)),VerticalAlignment=VerticalAlignment.Top,Margin=new Thickness(0,8,0,0)};DockPanel.SetDock(a,Dock.Left);line.Children.Add(a);line.Children.Add(donorBox);who.Children.Add(line);}
                else who.Children.Add(donorBox);
            }
            var box=new CheckBox{IsChecked=on.Contains(name),Margin=new Thickness(8,2,6,2),VerticalAlignment=VerticalAlignment.Center};AutomationProperties.SetName(box,describe);box.ToolTip=r==null?"Use this saved edit":"Use this replacement";
            box.Click+=(o,e)=>SetOn(name,box.IsChecked==true);Grid.SetColumn(box,4);row.Children.Add(box);
            var moreButton=new Button{Style=(Style)Window.FindResource("IconButton"),Padding=new Thickness(7,4,7,4),VerticalAlignment=VerticalAlignment.Center,ToolTip="More",Content=new System.Windows.Shapes.Path{Data=(Geometry)Window.FindResource("IconMore"),Style=(Style)Window.FindResource("Icon"),StrokeThickness=3,Width=14,Height=14}};
            AutomationProperties.SetName(moreButton,"More actions: "+describe);Grid.SetColumn(moreButton,5);row.Children.Add(moreButton);
            moreButton.Click+=(o,e)=>{var menu=new ContextMenu();
                menu.Items.Add(Item("Show in Characters",()=>{SelectCharacter(owner,s);Navigate("Characters");}));
                menu.Items.Add(Item("Remove\u2026",async()=>{if(!busy)await Run("library-remove",new Dictionary<string,object>{{"kind","asset"},{"name",name}});}));
                ShowMenu(menu,moreButton);};
            if(String.IsNullOrEmpty(note))return row;
            var stack=new StackPanel();stack.Children.Add(row);
            stack.Children.Add(new TextBlock{Text=note,Foreground=new SolidColorBrush(note.Contains("share game files")||note.Contains("refuses")?Color.FromRgb(232,199,122):Color.FromRgb(150,172,196)),FontSize=11,TextWrapping=TextWrapping.Wrap,Margin=new Thickness(38,0,0,4)});
            return stack;
        }
        // One switchable line: [switch] [thumbnail] [donor portrait] label ... [⋯]. The label is plain
        // text beside the switch: only the switch track toggles (alpha.3 hit-testing).
        FrameworkElement EntryRow(string name,string label,string note,CharacterItem owner,Slot slot,FrameworkElement thumb=null,FrameworkElement badge=null){
            var row=new Grid{Margin=new Thickness(0,0,0,4)};row.ColumnDefinitions.Add(new ColumnDefinition());row.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
            var left=new StackPanel();var line=new StackPanel{Orientation=Orientation.Horizontal};left.Children.Add(line);
            var box=new CheckBox{IsChecked=on.Contains(name),Margin=new Thickness(0,2,8,2)};AutomationProperties.SetName(box,label);box.Click+=(s,e)=>SetOn(name,box.IsChecked==true);line.Children.Add(box);
            if(thumb!=null)line.Children.Add(thumb);
            if(badge!=null){badge.Margin=new Thickness(0,0,6,0);line.Children.Add(badge);}
            line.Children.Add(new TextBlock{Text=label,ToolTip=label,Foreground=new SolidColorBrush(Color.FromRgb(217,230,244)),VerticalAlignment=VerticalAlignment.Center,TextTrimming=TextTrimming.CharacterEllipsis,MaxWidth=Math.Max(120,playCardWidth-170)});
            if(!String.IsNullOrEmpty(note))left.Children.Add(new TextBlock{Text=note,Foreground=new SolidColorBrush(note.Contains("share game files")||note.Contains("refuses")?Color.FromRgb(232,199,122):Color.FromRgb(150,172,196)),FontSize=11,TextWrapping=TextWrapping.Wrap,Margin=new Thickness(44,0,0,2)});
            row.Children.Add(left);
            var moreButton=new Button{Style=(Style)Window.FindResource("IconButton"),Padding=new Thickness(7,4,7,4),VerticalAlignment=VerticalAlignment.Top,ToolTip="More",Content=new System.Windows.Shapes.Path{Data=(Geometry)Window.FindResource("IconMore"),Style=(Style)Window.FindResource("Icon"),StrokeThickness=3,Width=14,Height=14}};
            AutomationProperties.SetName(moreButton,"More actions: "+label);Grid.SetColumn(moreButton,1);row.Children.Add(moreButton);
            moreButton.Click+=(s,e)=>{var menu=new ContextMenu();
                if(owner!=null&&slot!=null)menu.Items.Add(Item("Show in Characters",()=>{SelectCharacter(owner,slot);Navigate("Characters");}));
                menu.Items.Add(Item("Remove…",async()=>{if(!busy)await Run("library-remove",new Dictionary<string,object>{{"kind","asset"},{"name",name}});}));
                ShowMenu(menu,moreButton);};
            return row;
        }

        // ------------------------------------------------------------------ artwork and previews (alpha.3)
        readonly Dictionary<string,BitmapImage> pictureCache=new Dictionary<string,BitmapImage>();
        readonly Dictionary<string,ImageSource> glyphs=new Dictionary<string,ImageSource>();
        BitmapImage Cached(string file){
            if(String.IsNullOrEmpty(file)||!File.Exists(file))return null;string key=file+"|"+File.GetLastWriteTimeUtc(file).Ticks;
            BitmapImage image;if(!pictureCache.TryGetValue(key,out image)){image=Picture(file);if(image==null)return null;if(pictureCache.Count>400)pictureCache.Clear();pictureCache[key]=image;}
            return image;
        }
        // Where the client has no verified icon: one consistent Studio glyph (never another picture).
        ImageSource Glyph(string key){
            ImageSource glyph;if(glyphs.TryGetValue(key,out glyph))return glyph;
            var group=new DrawingGroup();group.Children.Add(new GeometryDrawing(new SolidColorBrush(Color.FromRgb(19,35,58)),null,new RectangleGeometry(new Rect(-4,-4,28,28))));
            group.Children.Add(new GeometryDrawing(null,new Pen(new SolidColorBrush(Color.FromRgb(121,148,178)),1.4){StartLineCap=PenLineCap.Round,EndLineCap=PenLineCap.Round,LineJoin=PenLineJoin.Round},(Geometry)Window.FindResource(key)));
            glyph=new DrawingImage(group);glyph.Freeze();glyphs[key]=glyph;return glyph;
        }
        ImageSource PortraitOf(string cid){return (ImageSource)Cached(S(D(D(state,"artwork"),"characters"),cid))??Glyph("IconCharacters");}
        ImageSource IconOf(string variant,string role){return (ImageSource)Cached(S(D(D(state,"artwork"),"appearances"),variant))??Glyph(role=="dorm"?"IconPajamas":"IconOutfit");}
        // The edit whose render this slot shows: its replacement's edited donor, or its own edit while on.
        string EditShown(Slot slot,Replacement repl){if(slot==null)return null;if(repl!=null)return UsesDonorEdit(repl)?repl.DonorEdit:null;return Direct(slot)&&IsOn(slot.Edit)?slot.Edit:null;}
        // The original reference, or the published edit's render; never the original standing in for an edit.
        ImageSource PreviewImage(string edit,Appearance a,bool back,out string status){
            status="";
            if(edit==null){if(a==null){status="This appearance is not in the catalog.";return null;}var original=Cached(back?a.PreviewBack:a.Preview);if(original==null)status="This outfit's preview is being prepared.";return original;}
            var previews=D(state,"editPreviews");var entry=D(D(previews,"entries"),edit);
            var image=Cached(S(entry,back?"back":"front"));if(image!=null)return image;
            var failed=D(previews,"failed");
            if(failed.ContainsKey(edit)){status="Edited preview unavailable. ⓘ shows why.";return null;}
            if(L(previews,"deferred").Cast<string>().Contains(edit)){status="The edited preview follows once this outfit's original preview is ready.";return null;}
            RequestEditPreviews(edit);var waiting=S(previews,"waiting");status=String.IsNullOrEmpty(waiting)?"Rendering the edited preview…":"Edited preview: "+waiting.ToLowerInvariant()+".";return null;
        }
        readonly HashSet<string> requestedPreviews=new HashSet<string>();bool previewRequestRunning,previewPollRunning;
        int previewGeneration;DateTime lastPreviewRelaunch=DateTime.MinValue;
        // A Blender save or a library change: answers to earlier preview requests are out of date.
        void InvalidatePreviews(){previewGeneration++;requestedPreviews.Clear();}
        readonly DispatcherTimer editPreviewTimer=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(1500)};
        // Ask the service to render what is missing (it deduplicates and keeps one worker); `first` goes first.
        async void RequestEditPreviews(string first,bool all=false){
            if(tool||closed||state==null)return;
            if(first!=null&&!all){if(requestedPreviews.Contains(first))return;requestedPreviews.Add(first);}
            if(previewRequestRunning)return;previewRequestRunning=true;
            int generation=previewGeneration;
            try{var request=new Dictionary<string,object>();if(first!=null)request["first"]=first;
                var r=await Task.Run(()=>Backend("edit-previews",request));ApplyEditPreviews(r,generation);}
            catch(Exception error){Trace.WriteLine(error.Message);}
            finally{previewRequestRunning=false;}
        }
        async Task PollEditPreviews(){
            if(closed||tool||previewPollRunning)return;previewPollRunning=true;int generation=previewGeneration;
            try{var r=await Task.Run(()=>Backend("edit-preview-status",null));ApplyEditPreviews(r,generation);}catch(Exception error){Trace.WriteLine(error.Message);}
            finally{previewPollRunning=false;}
        }
        void ApplyEditPreviews(Dictionary<string,object> r,int generation){
            if(r==null||state==null)return;
            if(generation!=previewGeneration){RequestEditPreviews(null,true);return;}  // answered before a newer save
            string before=json.Serialize(state.ContainsKey("editPreviews")?state["editPreviews"]:null);state["editPreviews"]=r;
            bool alive=S(r,"workerAlive")=="True",pending=L(r,"pending").Any();
            if(pending&&!alive&&(DateTime.UtcNow-lastPreviewRelaunch).TotalSeconds>10){lastPreviewRelaunch=DateTime.UtcNow;RequestEditPreviews(null,true);}  // a stranded queue
            bool working=pending||alive||!String.IsNullOrEmpty(S(r,"working"));
            if(working)editPreviewTimer.Start();else editPreviewTimer.Stop();
            if(json.Serialize(r)!=before){ShowSlot();BuildPlayList();if(previewChanged!=null)previewChanged();}
        }
        Action previewChanged;  // the open Replace dialog's refresh

        public string menuShot;
        public void ShotOutfitMenu(){ShowOutfitMenu();}
        // QA render of a context menu: its items in a panel styled like the open menu.
        void ShotMenu(ContextMenu menu,string file){
            var items=menu.Items.Cast<object>().ToList();menu.Items.Clear();var panel=new StackPanel();foreach(var item in items)panel.Children.Add((UIElement)item);
            var w=new Window{Width=360,Background=new SolidColorBrush(Color.FromRgb(10,17,30)),Foreground=Brushes.White,FontFamily=new FontFamily("Segoe UI"),Content=new Border{Background=new SolidColorBrush(Color.FromRgb(22,35,56)),BorderBrush=new SolidColorBrush(Color.FromRgb(60,81,107)),BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(8),Padding=new Thickness(4),Margin=new Thickness(10),Child=panel}};
            foreach(DictionaryEntry entry in Window.Resources)w.Resources[entry.Key]=entry.Value;Shot(w,file);
        }
        void Shot(Window w,string file){
            var el=(FrameworkElement)w.Content;w.Content=null;
            var host=new Border{Background=w.Background,Child=el,Width=w.Width};
            foreach(DictionaryEntry entry in w.Resources)host.Resources[entry.Key]=entry.Value;
            TextElement.SetForeground(host,w.Foreground);TextElement.SetFontFamily(host,w.FontFamily);
            host.Measure(new Size(w.Width,Double.PositiveInfinity));host.Arrange(new Rect(host.DesiredSize));host.UpdateLayout();
            Window.Dispatcher.Invoke(new Action(()=>{}),DispatcherPriority.ApplicationIdle);host.UpdateLayout();
            var image=new RenderTargetBitmap((int)Math.Ceiling(host.ActualWidth),(int)Math.Ceiling(host.ActualHeight),96,96,PixelFormats.Pbgra32);image.Render(host);
            var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(image));using(var f=File.Create(file))png.Save(f);
        }

        // ------------------------------------------------------------------ availability and status
        void UpdateStart(){
            var conflicts=Conflicts();bool prepared=PreparedDraft();
            string recovery=RecoveryNote();
            E<Button>("StartGame").IsEnabled=!busy&&!Playing()&&recovery==null&&prepared&&conflicts.Count==0;
            if(recovery!=null&&!Playing()){E<Button>("PrepareSelection").IsEnabled=false;E<Button>("PrepareSelection").ToolTip=recovery;}
            E<Button>("StartGame").ToolTip=Playing()?"The game is running":recovery!=null?recovery:conflicts.Count>0?"Resolve the highlighted choice first":prepared?"Start with the prepared files":"Prepare first";
            E<TextBlock>("ReadyNote").ToolTip=recovery;
            Text("ReadyNote",Playing()?"Game running. Prepare and Start unlock after it closes.":recovery!=null?recovery:conflicts.Count>0?"Can't start: "+conflicts[0]:prepared?"Ready. Start uses the prepared files.":"Prepare your changes to enable Start.");
        }
        void Availability(){
            foreach(string n in actionNames)E<Button>(n).IsEnabled=!busy;
            if(Playing())foreach(string n in new[]{"StartGame","PrepareSelection","Restore","RefreshGame"})E<Button>(n).IsEnabled=false;
            foreach(string n in new[]{"CharacterList","LanguageChoice","NoFade","CloseAfterStart","CharacterSearch"})E<Control>(n).IsEnabled=!busy;
            if(busy)foreach(string n in new[]{"EnhancedAngles","WikiHotkey","AutoUpdate","GraphicsModules","OtherModules","ToolsModules"})E<UIElement>(n).IsEnabled=false;
            else if(state!=null)FillGameSettingsEnabled();
            E<Grid>("PlayList").IsEnabled=!busy;  // the cards' controls follow it (alpha.2 review)
            E<CheckBox>("SlotSwitch").IsEnabled=!busy;E<Button>("InfoButton").IsEnabled=true;
            UpdateStart();
        }
        void Busy(bool value,string message=null){busy=value;if(!value&&syncQueued&&!syncing&&!closed){editSync.Stop();editSync.Start();}Availability();E<ProgressBar>("ActivityProgress").Visibility=value?Visibility.Visible:Visibility.Collapsed;if(message!=null){Text("StatusTitle",value?"WORKING":IdleTitle());Text("StatusText",message);}}
        // A Blender save creates a staging folder in edits/.saving and removes it when published (or
        // failed). Block Studio from that moment until the backend confirms no save is in flight and
        // the refreshed library is shown; the backend separately refuses Prepare/Start meanwhile.
        void WatchEdits(){
            try{var folder=Path.Combine(root,"Components","Editor","workspace","edits",".saving");Directory.CreateDirectory(folder);
                editWatcher=new FileSystemWatcher(folder){NotifyFilter=NotifyFilters.DirectoryName|NotifyFilters.FileName,IncludeSubdirectories=false};
                FileSystemEventHandler changed=(s,e)=>QueueEditSync(e.Name);RenamedEventHandler renamed=(s,e)=>QueueEditSync(e.Name);
                editWatcher.Created+=changed;editWatcher.Deleted+=changed;editWatcher.Renamed+=renamed;editWatcher.Error+=(s,e)=>QueueEditSync("rescan");editWatcher.EnableRaisingEvents=true;
                var kept=Path.Combine(root,"Components","Editor","workspace","edits",".unsaved-kept");Directory.CreateDirectory(kept);
                keptWatcher=new FileSystemWatcher(kept,"*.txt"){NotifyFilter=NotifyFilters.FileName|NotifyFilters.LastWrite};
                keptWatcher.Created+=changed;keptWatcher.Changed+=changed;keptWatcher.Error+=(s,e)=>QueueEditSync("rescan");keptWatcher.EnableRaisingEvents=true;
            }catch(Exception error){Log("Saved-edit watcher unavailable: "+error.Message);}
        }
        void QueueEditSync(string name){
            if(closed||String.IsNullOrEmpty(name)||name.StartsWith("publish.lock",StringComparison.OrdinalIgnoreCase))return;
            if(!Window.Dispatcher.CheckAccess()){Window.Dispatcher.BeginInvoke(new Action(()=>QueueEditSync(name)));return;}
            syncQueued=true;ShowSync(true);if(!busy&&!syncing){editSync.Stop();editSync.Start();}
        }
        void ShowSync(bool value){E<Border>("SyncOverlay").Visibility=value?Visibility.Visible:Visibility.Collapsed;if(value){E<Border>("SyncOverlay").Focus();Text("StatusTitle","LOADING");Text("StatusText","Loading character changes…");}}
        async Task SyncEdits(){
            if(closed||busy||syncing)return;
            syncing=true;syncQueued=false;actionVersion++;Busy(true,"Loading character changes…");ShowSync(true);var since=lastSync;
            try{
                var r=await Task.Run(()=>Backend("edit-sync",new Dictionary<string,object>{{"since",since}}));
                double cursor;if(Double.TryParse(S(r,"cursor"),NumberStyles.Float,CultureInfo.InvariantCulture,out cursor))lastSync=Math.Max(lastSync,cursor);
                var update=await Task.Run(()=>Backend("status",null));ApplyLibrarySnapshot(update,true);
                InvalidatePreviews();RequestEditPreviews(EditShown(currentSlot,Active(currentSlot)),true);  // a new save: render it
                if(L(r,"kept").Any()){Log(S(r,"message"));MessageBox.Show(Window,S(r,"message"),"Character edit not saved",MessageBoxButton.OK,MessageBoxImage.Warning);}else Log(S(r,"message"));
                Text("StatusTitle",IdleTitle());
            }catch(Exception error){Log(error.Message);Text("StatusTitle","ACTION NEEDED");MessageBox.Show(Window,error.Message,"LUK.GG Studio",MessageBoxButton.OK,MessageBoxImage.Information);}
            finally{syncing=false;ShowSync(syncQueued);Busy(false);}
        }
        void WatchSession(){var folder=Path.Combine(root,"data");Directory.CreateDirectory(folder);sessionWatcher=new FileSystemWatcher(folder,"session.json"){NotifyFilter=NotifyFilters.FileName|NotifyFilters.LastWrite};FileSystemEventHandler changed=(s,e)=>QueueSessionRefresh();RenamedEventHandler renamed=(s,e)=>QueueSessionRefresh();sessionWatcher.Changed+=changed;sessionWatcher.Created+=changed;sessionWatcher.Renamed+=renamed;sessionWatcher.EnableRaisingEvents=true;}
        void QueueSessionRefresh(){if(closed)return;Window.Dispatcher.BeginInvoke(new Action(()=>{if(!closed){sessionRefresh.Stop();sessionRefresh.Start();}}));}
        void ApplySessionSnapshot(Dictionary<string,object> update){
            bool wasPlaying=Playing();string phase=S(D(state,"session"),"phase");state["session"]=D(update,"session");state["gameRunning"]=S(update,"gameRunning")=="True";
            // alpha.4 (Codex review): a session that ends without restoring locks Prepare/Start at once;
            // any ended session then gets a full refresh, which recomputes the recovery state.
            string now=S(D(state,"session"),"phase");
            if(now!=phase&&(now=="failed"||now=="restore-pending"||now=="recovery-needed"))state["recovery"]=new Dictionary<string,object>{{"kind","session"},{"message","The last game session did not finish restoring game files. Close the game and the official launcher, then use Restore game files."}};
            Availability();BuildPlayList();
            if(now!=phase&&(now=="finished"||now=="failed"||now=="restore-pending"||now=="recovery-needed")&&!busy){var _=RefreshLibraryQuietly();}
            if(!busy){Text("StatusTitle",IdleTitle());if(wasPlaying!=Playing()||phase!=S(D(state,"session"),"phase"))Text("StatusText",Playing()?"The game is running. You can plan your next changes.":"Game closed. Prepare your changes when ready.");}
        }
        async Task RefreshSessionQuietly(){if(closed||busy||checkingSession||state==null)return;checkingSession=true;int version=actionVersion;try{var update=await Task.Run(()=>Backend("session-status",null));if(!closed&&!busy&&version==actionVersion)ApplySessionSnapshot(update);}catch(Exception error){Trace.WriteLine(error.Message);}finally{checkingSession=false;}}
        async Task StartReferences(){
            if(closed||checkingReferences||tool)return;checkingReferences=true;int version=actionVersion;
            try{var update=await Task.Run(()=>Backend("preview-start",null));if(!closed){if(!busy&&version==actionVersion)ApplyPreviewSnapshot(update);referenceRefresh.Start();}}
            catch(Exception error){Text("ReferenceProgress","Outfit references can be resumed from About.");Trace.WriteLine(error.Message);}
            finally{checkingReferences=false;}
        }
        async Task RefreshReferences(){
            if(closed||busy||checkingReferences)return;checkingReferences=true;int version=actionVersion;
            try{var update=await Task.Run(()=>Backend("preview-status",null));if(closed||busy||version!=actionVersion)return;ApplyPreviewSnapshot(update);string phase=S(update,"phase");if(phase=="complete"||phase=="failed"||phase=="interrupted"||phase=="idle")referenceRefresh.Stop();
                if((state==null||characters.Count==0)&&S(update,"catalogReady")=="True")await RefreshLibraryQuietly();}
            catch(Exception error){referenceRefresh.Stop();Text("ReferenceProgress","Outfit references can be resumed from About.");Trace.WriteLine(error.Message);}
            finally{checkingReferences=false;}
        }
        string lastReferencePhase;
        void ApplyPreviewSnapshot(Dictionary<string,object> update){
            if(update==null)return;
            if(update.ContainsKey("artwork")&&state!=null){var art=D(update,"artwork");if(json.Serialize(art)!=json.Serialize(D(state,"artwork"))){state["artwork"]=art;UpdateSummaries();BuildPlayList();}}bool authoritative=S(update,"catalogReady")=="True";var entries=L(update,"entries").Cast<Dictionary<string,object>>().ToArray();
            foreach(var a in appearances){var row=entries.FirstOrDefault(x=>S(x,"id")==a.Id&&S(x,"variant")==a.Variant);if(row!=null||authoritative){a.Preview=S(row,"front");a.PreviewBack=S(row,"back");}}
            string done=S(update,"completed"),total=S(update,"total"),phase=S(update,"phase");
            if(phase=="complete"&&lastReferencePhase!="complete"&&L(D(state,"editPreviews"),"deferred").Any())RequestEditPreviews(null,true);  // their references exist now
            lastReferencePhase=phase;
            if(phase=="waiting-recovery")Text("ReferenceProgress",String.IsNullOrEmpty(total)?"Outfit references paused: restore game files.":done+" / "+total+" outfit references ready · restore game files to resume");
            else if(!String.IsNullOrEmpty(total)&&total!="0")Text("ReferenceProgress",done+" / "+total+" outfit references ready"+(phase=="failed"||phase=="interrupted"?" · resume from About":phase=="rendering"||phase=="indexing"||phase=="starting"?" · preparing in the background":""));
            else if(phase=="failed"||phase=="interrupted")Text("ReferenceProgress","Outfit references can be resumed from About.");
            ShowSlot();
        }
        Dictionary<string,object> PendingDuplicate(Appearance a){return L(D(state,"editMigration"),"pending").Cast<Dictionary<string,object>>().FirstOrDefault(x=>S(x,"identity")==a.Id+":"+a.Skin);}
        readonly HashSet<string> askedDuplicates=new HashSet<string>();
        async Task AskDuplicates(){foreach(var item in L(D(state,"editMigration"),"pending").Cast<Dictionary<string,object>>().ToArray()){if(!askedDuplicates.Add(S(item,"identity")))continue;if(!await ChooseDuplicate(item))break;}}
        async Task<bool> ChooseDuplicate(Dictionary<string,object> item){
            var options=L(item,"options").Cast<Dictionary<string,object>>().Select(d=>S(d,"name")+"  ·  "+(L(d,"selectedIn").Any()?"used in "+String.Join(", ",L(d,"selectedIn").Cast<string>()):"not switched on anywhere")+"  ·  saved "+new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc).AddSeconds(Convert.ToDouble(d.ContainsKey("modified")?d["modified"]:(object)0,CultureInfo.InvariantCulture)).ToLocalTime().ToString("yyyy-MM-dd HH:mm")).ToArray();
            var names=L(item,"options").Cast<Dictionary<string,object>>().Select(d=>S(d,"name")).ToArray();
            var panel=new StackPanel{Margin=new Thickness(22)};panel.Children.Add(new TextBlock{Text=S(item,"label")+" has more than one saved edit from an earlier version. Choose the one to keep. Studio does not pick or merge them; the others move to an internal archive.",TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,0,0,14)});
            var box=new ComboBox{ItemsSource=options,SelectedIndex=-1};panel.Children.Add(box);
            var button=new Button{Content="Keep this edit",Margin=new Thickness(0,14,0,0),IsEnabled=false};box.SelectionChanged+=(s,e)=>button.IsEnabled=box.SelectedIndex>=0;panel.Children.Add(button);
            panel.Children.Add(new TextBlock{Text="Close this window to decide later. This outfit cannot be edited until you choose.",Style=(Style)Window.FindResource("Hint"),Margin=new Thickness(0,12,0,0)});
            var dialog=Dialog("Choose the saved edit to keep",panel);dialog.Width=600;button.Click+=(s,e)=>dialog.DialogResult=true;
            if(dialog.ShowDialog()!=true||box.SelectedIndex<0)return false;
            return await Run("edit-migration-choose",new Dictionary<string,object>{{"identity",S(item,"identity")},{"keep",names[box.SelectedIndex]}});
        }
        // Edited-preview and artwork state are not part of every status answer: keep them (Codex review).
        void KeepPreviewState(Dictionary<string,object> update){
            if(state==null||update==null)return;
            if(!update.ContainsKey("editPreviews")&&state.ContainsKey("editPreviews"))update["editPreviews"]=state["editPreviews"];
        }
        void ApplyLibrarySnapshot(Dictionary<string,object> update,bool keepDraft){
            KeepPreviewState(update);
            if(keepDraft&&state!=null){
                foreach(var entry in D(D(update,"selection"),"donorUse"))if(!donorUse.ContainsKey(entry.Key))donorUse[entry.Key]=Convert.ToString(entry.Value,CultureInfo.InvariantCulture);
                var draft=Selection();var config=D(update,"selection");foreach(var entry in draft)config[entry.Key]=entry.Value;}
            state=update;Fill(keepDraft);Availability();
        }
        async Task RefreshLibraryQuietly(){if(closed||busy||refreshing)return;refreshing=true;int version=actionVersion;try{var update=await Task.Run(()=>Backend("status",null));if(!closed&&!busy&&version==actionVersion)ApplyLibrarySnapshot(update,true);}catch(Exception error){Trace.WriteLine(error.Message);}finally{refreshing=false;}}
        async Task Reload(bool announce){Busy(true,announce?"Reading your library…":null);try{var update=await Task.Run(()=>Backend("status",null));KeepPreviewState(update);state=update;Fill(false);}catch(Exception e){Log(e.Message);Text("StatusTitle","ACTION NEEDED");}finally{Busy(false);}}
        async Task<bool> Run(string action,Dictionary<string,object> request){
            actionVersion++;Busy(true,action=="start"?"Starting your prepared selection…":action=="prepare"?"Preparing your selection…":"Working on your request…");
            try{
                await WaitForSave();  // a running autosave finishes first: this action's selection is newer
                if(action=="prepare"||action=="start")await FlushShared();  // alpha.5: a pending module-setting save lands first
                if(savePending&&action!="prepare"&&action!="start"){saveTimer.Stop();var draft=Selection();var saved=await Task.Run(()=>Backend("selection-save",draft));savePending=false;ApplySaved(draft,saved);}
                var r=await Task.Run(()=>Backend(action,request));
                if(r!=null&&r.ContainsKey("confirm")){Busy(false);if(MessageBox.Show(Window,S(r,"confirm"),"LUK.GG Studio",MessageBoxButton.YesNo,MessageBoxImage.Question)!=MessageBoxResult.Yes){Log("Cancelled. Nothing was changed.");return false;}Busy(true,"Working on your request…");var confirmed=new Dictionary<string,object>(request??new Dictionary<string,object>());confirmed["confirmed"]=true;r=await Task.Run(()=>Backend(action,confirmed));}
                if(action=="prepare"||action=="start")savePending=false;
                var update=await Task.Run(()=>Backend("status",null));ApplyLibrarySnapshot(update,action!="prepare"&&action!="start");
                if(action=="library-remove"||action=="edit-reset"||action=="outfit-create"||action=="edit-migration-choose"){
                    // taken after the change under the publication lock: names no longer in the library are gone
                    var gone=on.Where(n=>!library.ContainsKey(n)).ToArray();foreach(var n in gone)on.Remove(n);if(gone.Length>0){ScheduleSave();RefreshViews();}
                    InvalidatePreviews();RequestEditPreviews(null,true);}  // a reset edit goes back to its original preview
                var enable=S(r,"enableName");if(!String.IsNullOrEmpty(enable)&&library.ContainsKey(enable))SetOn(enable,true);
                Log(S(r,"message"));if(action=="prepare")sharedChanged=false;
                Text("StatusTitle",action=="prepare"?"PREPARED":IdleTitle());return true;
            }catch(Exception e){Log(e.Message);Text("StatusTitle","ACTION NEEDED");Busy(false);ShowFailure(action,e.Message);return false;}
            finally{Busy(false);}
        }
        void Log(string line){if(closed||String.IsNullOrEmpty(line))return;if(!Window.Dispatcher.CheckAccess()){Window.Dispatcher.BeginInvoke(new Action(()=>Log(line)));return;}E<TextBox>("ActivityLog").AppendText(DateTime.Now.ToString("HH:mm:ss")+"  "+line+Environment.NewLine);E<TextBox>("ActivityLog").ScrollToEnd();Text("StatusText",line);}
        Dictionary<string,object> Backend(string action,Dictionary<string,object> request){lock(serviceGate)return BackendCore(action,request);}
        Dictionary<string,object> BackendCore(string action,Dictionary<string,object> request){
            var folder=Path.Combine(root,"data","requests");Directory.CreateDirectory(folder);var input=Path.Combine(folder,Guid.NewGuid().ToString("N")+".json");File.WriteAllText(input,json.Serialize(request??new Dictionary<string,object>()),new UTF8Encoding(false));
            var psi=new ProcessStartInfo(Path.Combine(root,"Components","Editor","python","python.exe"),"-X utf8 "+Quote(Path.Combine(root,"app","service.py"))+" "+Quote(action)+" "+Quote(input)){UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,WorkingDirectory=root,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
            try{using(var p=Process.Start(psi)){var errors=new StringBuilder();p.ErrorDataReceived+=(s,e)=>{if(e.Data!=null)errors.AppendLine(e.Data);};p.BeginErrorReadLine();Dictionary<string,object> result=null;string failure=null,line;while((line=p.StandardOutput.ReadLine())!=null){if(line.StartsWith("LOG "))Log(line.Substring(4));else if(line.StartsWith("RESULT "))result=json.DeserializeObject(line.Substring(7))as Dictionary<string,object>;else if(line.StartsWith("FAIL "))failure=line.Substring(5);}p.WaitForExit();if(failure!=null)throw new Exception(failure);if(result==null||p.ExitCode!=0)throw new Exception("The local service stopped without a result. "+errors);return result;}}finally{File.Delete(input);}
        }
        static string Quote(string s){return "\""+s.Replace("\\\"","\\\\\"").Replace("\"","\\\"")+"\"";}
        static BitmapImage Picture(string file){if(String.IsNullOrEmpty(file)||!File.Exists(file))return null;try{var b=new BitmapImage();b.BeginInit();b.CacheOption=BitmapCacheOption.OnLoad;b.UriSource=new Uri(file);b.EndInit();b.Freeze();return b;}catch(Exception){return null;}}
        // ------------------------------------------------------------------ alpha.4: failures and bug reports
        static readonly Dictionary<string,string> OperationNames=new Dictionary<string,string>{{"prepare","Prepare"},{"start","Start"},{"restore","Restore game files"},{"refresh","Refresh game data"},{"outfit-create","Create replacement"},{"library-remove","Remove"},{"edit-open","Open in Blender"},{"edit-reset","Reset edit"},{"wiki-setting","Wiki shortcut"}};
        static string OperationName(string action){string name;return action!=null&&OperationNames.TryGetValue(action,out name)?name:"The action";}
        TextBlock Para(string text,double size=12.5,string color="#C5D4E4"){return new TextBlock{Text=text,TextWrapping=TextWrapping.Wrap,FontSize=size,Foreground=(Brush)new BrushConverter().ConvertFromString(color),Margin=new Thickness(0,0,0,8)};}
        // Failed operation: summary, expandable technical details (the frozen failure snapshot), Copy error, Report bug, Close.
        void ShowFailure(string action,string message){
            string op=OperationName(action),details=message;
            try{var f=L(Backend("diagnostics-failures",null),"failures").Cast<Dictionary<string,object>>().FirstOrDefault();
                if(f!=null&&S(f,"error")==message)details=S(f,"time")+"  "+S(f,"operationLabel")+Environment.NewLine+S(f,"errorType")+": "+S(f,"error")+Environment.NewLine+Environment.NewLine+S(f,"traceback");}catch(Exception){}
            var panel=new StackPanel{Margin=new Thickness(18)};
            panel.Children.Add(Para(op+" did not complete",16,"#F6EEDC"));panel.Children.Add(Para(message));
            var box=new TextBox{Text=details,IsReadOnly=true,TextWrapping=TextWrapping.Wrap,AcceptsReturn=true,Height=160,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,FontFamily=new FontFamily("Consolas"),FontSize=11};
            panel.Children.Add(new Expander{Header="Technical details",Content=box,Margin=new Thickness(0,0,0,10)});
            var buttons=new WrapPanel{HorizontalAlignment=HorizontalAlignment.Right};panel.Children.Add(buttons);
            var dialog=Dialog("LUK.GG Studio",panel);
            var copy=new Button{Content="Copy error",Style=(Style)Window.FindResource("Quiet"),Margin=new Thickness(0,0,8,0)};copy.Click+=async(s,e)=>{var raw=op+" failed: "+message+Environment.NewLine+details;
                try{var r=await Task.Run(()=>Backend("diagnostics-redact",new Dictionary<string,object>{{"text",raw}}));Clipboard.SetText(S(r,"text"));}
                catch(Exception){try{Clipboard.SetText(op+" failed. Use Report bug to save the details.");}catch(Exception){}}};
            var report=new Button{Content="Report bug",Style=(Style)Window.FindResource("Quiet"),Margin=new Thickness(0,0,8,0)};report.Click+=(s,e)=>{dialog.Close();ReportBug(action,message);};
            var close=new Button{Content="Close",Style=(Style)Window.FindResource("Primary"),IsDefault=true,IsCancel=true};close.Click+=(s,e)=>dialog.Close();
            buttons.Children.Add(copy);buttons.Children.Add(report);buttons.Children.Add(close);dialog.ShowDialog();
        }
        // Report a bug: the tester describes it; Studio fills in versions, configuration and logs.
        // Nothing is uploaded: Copy summary (Markdown) or Export ZIP to send by hand.
        Task ReportBug(string action,string message){
            var panel=new StackPanel{Margin=new Thickness(18)};
            panel.Children.Add(Para("Report a bug",16,"#F6EEDC"));
            panel.Children.Add(Para("Describe what happened. Studio adds its version, your character configuration, game and LUK.GG core versions and recent logs. Your user name and private paths are removed. Game files, backups, artwork and Blender projects are never included. Nothing is sent automatically.",11.5,"#A9C2D8"));
            var category=new ComboBox{Margin=new Thickness(0,0,0,8)};AutomationProperties.SetName(category,"Bug category");
            foreach(var c in new[]{"Prepare or Start","Game files or recovery","Character editing (Blender)","Previews or artwork","Play or Characters page","Game settings or Wiki","Installation or update","Other"})category.Items.Add(c);
            category.SelectedIndex=action=="prepare"||action=="start"?0:action=="restore"?1:action=="wiki-setting"?5:action!=null&&action.StartsWith("edit")?2:7;
            panel.Children.Add(category);
            Func<string,string,TextBox> field=(label,text)=>{panel.Children.Add(Para(label,12,"#C5D4E4"));var t=new TextBox{Text=text??"",AcceptsReturn=true,TextWrapping=TextWrapping.Wrap,Height=58,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,Margin=new Thickness(0,0,0,8)};AutomationProperties.SetName(t,label);panel.Children.Add(t);return t;};
            var happened=field("What happened",message==null?"":OperationName(action)+" failed: "+message);var expected=field("What you expected","");var steps=field("Steps to reproduce","");
            var logs=new CheckBox{Content="Include recent logs (redacted)",IsChecked=true};var verbose=new CheckBox{Content="Verbose logs (larger)",IsChecked=false};panel.Children.Add(logs);panel.Children.Add(verbose);
            var shots=new List<string>();var shotNote=Para("No screenshots added.",11,"#A9C2D8");
            var add=new Button{Content="Add screenshot…",Style=(Style)Window.FindResource("Link"),HorizontalAlignment=HorizontalAlignment.Left,Margin=new Thickness(0,6,0,2)};
            add.Click+=(s,e)=>{var pick=new Microsoft.Win32.OpenFileDialog{Filter="Screenshots (*.png;*.jpg;*.jpeg)|*.png;*.jpg;*.jpeg",Multiselect=true};if(pick.ShowDialog()==true){shots.AddRange(pick.FileNames.Take(5-shots.Count));shotNote.Text=shots.Count+" screenshot"+(shots.Count==1?"":"s")+": "+String.Join(", ",shots.Select(Path.GetFileName));}};
            panel.Children.Add(add);panel.Children.Add(shotNote);
            var status=Para("",11.5,"#8CD6E6");panel.Children.Add(status);
            var buttons=new WrapPanel{HorizontalAlignment=HorizontalAlignment.Right,Margin=new Thickness(0,6,0,0)};panel.Children.Add(buttons);
            var dialog=Dialog("LUK.GG Studio · Report a bug",panel);dialog.Width=520;
            Func<Dictionary<string,object>> request=()=>new Dictionary<string,object>{{"category",category.SelectedItem as string},{"happened",happened.Text},{"expected",expected.Text},{"steps",steps.Text},{"includeLogs",logs.IsChecked==true},{"verbose",verbose.IsChecked==true},{"screenshots",shots.ToArray()}};
            var copy=new Button{Content="Copy summary",Style=(Style)Window.FindResource("Quiet"),Margin=new Thickness(0,0,8,0),ToolTip="Copy a Markdown summary for Discord or GitHub"};
            copy.Click+=async(s,e)=>{var r=request();try{var md=await Task.Run(()=>Backend("diagnostics-summary",r));Clipboard.SetText(S(md,"markdown"));status.Text="Summary copied. Paste it into Discord or a GitHub issue.";}catch(Exception ex){status.Text=ex.Message;}};
            var export=new Button{Content="Save diagnostic ZIP",Style=(Style)Window.FindResource("Primary"),Margin=new Thickness(0,0,8,0)};
            export.Click+=async(s,e)=>{var r=request();export.IsEnabled=false;status.Text="Saving…";
                try{var res=await Task.Run(()=>Backend("diagnostics-export",r));var file=S(res,"path");var notes=L(res,"notes").Cast<object>().Select(o=>Convert.ToString(o,CultureInfo.InvariantCulture)).ToArray();
                    status.Text="Saved. Review it, then send it by hand."+(notes.Length>0?" Left out: "+String.Join("; ",notes):"");
                    if(File.Exists(file))Process.Start(new ProcessStartInfo("explorer.exe","/select,"+Quote(file)){UseShellExecute=false});
                    Log(S(res,"message"));}
                catch(Exception ex){status.Text=ex.Message;}finally{export.IsEnabled=true;}};
            var close=new Button{Content="Close",Style=(Style)Window.FindResource("Quiet"),IsCancel=true};close.Click+=(s,e)=>dialog.Close();
            buttons.Children.Add(copy);buttons.Children.Add(export);buttons.Children.Add(close);
            dialog.ShowDialog();return Task.FromResult(0);
        }
        Window Dialog(string title,FrameworkElement content){
            var dialog=new Window{Owner=Window.IsLoaded?Window:null,Title=title,Width=430,SizeToContent=SizeToContent.Height,ResizeMode=ResizeMode.NoResize,WindowStartupLocation=WindowStartupLocation.CenterOwner,Background=new SolidColorBrush(Color.FromRgb(17,28,46)),Foreground=Brushes.White,FontFamily=new FontFamily("Segoe UI"),Content=content};
            foreach(DictionaryEntry entry in Window.Resources)dialog.Resources[entry.Key]=entry.Value;return dialog;
        }
        Task Open(string rel){var path=Path.Combine(root,rel.Replace('/',Path.DirectorySeparatorChar));if(!Path.HasExtension(path))Directory.CreateDirectory(path);if(File.Exists(path)||Directory.Exists(path))Process.Start(new ProcessStartInfo(path){UseShellExecute=true});return Task.FromResult(0);}
        // alpha.4: a recovery state (Studio journal or a damaged official LUK.GG original) locks Prepare
        // and Start; the saved selection stays visible and unchanged.
        bool anglesChosen,sharedChanged;string wikiSaved;
        // alpha.4: values chosen in Studio win; otherwise the shared core's current values are shown.
        void FillGameSettings(Dictionary<string,object> config){
            var g=D(state,"gameSettings");
            anglesChosen=S(config,"enhancedAngles")!="";E<CheckBox>("EnhancedAngles").IsChecked=anglesChosen?S(config,"enhancedAngles")=="True":S(g,"enhancedAngles")=="True";
            E<CheckBox>("EnhancedAngles").IsEnabled=anglesChosen||S(g,"enhancedAngles")!="";
            BuildModuleSettings();
            var wiki=D(g,"wiki");var box=E<ComboBox>("WikiHotkey");box.Items.Clear();
            foreach(var o in L(wiki,"options").Cast<Dictionary<string,object>>())box.Items.Add(new Option{Id=S(o,"value"),Label=S(o,"label")});
            wikiSaved=S(wiki,"hotkey");box.SelectedItem=box.Items.Cast<Option>().FirstOrDefault(o=>o.Id==wikiSaved);box.IsEnabled=box.Items.Count>0;
            var launcher=D(g,"launcher");var notes=new List<string>();
            if(box.Items.Count==0)notes.Add("The installed LUK.GG core has no Wiki module.");
            else if(S(g,"wikiInstalled")!="True")notes.Add("The Wiki is not downloaded yet: turn it on once in the official launcher's Mods window.");
            else if(S(launcher,"integrated")!="True"||S(launcher,"sameCore")!="True")notes.Add((S(launcher,"problem")!=""?S(launcher,"problem"):"The official launcher integration was not found.")+" Studio cannot open the Wiki window.");
            else notes.Add("Opens over the game in windowed or borderless mode (not exclusive fullscreen). It keeps running after Studio closes and closes with the game.");
            var taken=L(g,"wikiLog").Cast<object>().Select(x=>Convert.ToString(x,CultureInfo.InvariantCulture)).LastOrDefault(x=>x.Contains("taken by another program"));
            if(taken!=null)notes.Add("Last start: the shortcut was taken by another program; pick another one.");
            Text("WikiNote",String.Join(" ",notes));
        }
        void FillGameSettingsEnabled(){
            var g=D(state,"gameSettings");
            E<CheckBox>("EnhancedAngles").IsEnabled=anglesChosen||S(g,"enhancedAngles")!="";
            E<ComboBox>("WikiHotkey").IsEnabled=E<ComboBox>("WikiHotkey").Items.Count>0;
            foreach(string n in new[]{"AutoUpdate","GraphicsModules","OtherModules","ToolsModules"})E<UIElement>(n).IsEnabled=true;
        }
        // alpha.4 first-run / dependency check: what Studio found, with the official repair route.
        void FillSetupCheck(){
            var g=D(state,"gameSettings");var launcher=D(g,"launcher");var lines=new List<string>();
            lines.Add((S(g,"gameFound")=="True"?"✓ Azur Promilia JP found":"✗ Azur Promilia JP not found: start the official launcher once, then reopen Studio."));
            lines.Add(S(g,"coreVersion")!=""?"✓ LUK.GG core "+S(g,"coreVersion")+" ("+S(g,"coreKind")+")":"✗ LUK.GG core not found: install it with the official LUK.GG installer (windows-install-azuprojp-mods.bat).");
            if(S(launcher,"integrated")=="True"&&S(launcher,"sameCore")=="True")lines.Add("✓ Official launcher integration"+(S(launcher,"launcherVersion")!=""?" (launcher "+S(launcher,"launcherVersion")+")":""));
            else lines.Add("! Official launcher integration: "+(S(launcher,"problem")!=""?S(launcher,"problem"):"not found")+" Studio still works; the Wiki and the launcher's Studio button need it.");
            lines.Add(D(g,"wiki").Count>0?"✓ In-game Wiki available":"! In-game Wiki not available in this core");
            var r=D(state,"recovery");if(S(r,"message")!="")lines.Add("! "+S(r,"message"));
            Text("SetupCheck",String.Join(Environment.NewLine,lines));
        }
        // ------------------------------------------------------------------ alpha.5: official module settings
        string CoreLine(){
            var g=D(state,"gameSettings");var gen=D(g,"general");var up=D(g,"updates");
            string line="LUK.GG core "+(S(gen,"version")!=""?S(gen,"version"):S(g,"coreVersion"));
            if(S(up,"checked")!=""){int n=L(up,"files").Count();line+=" · "+(S(up,"held")!=""?"update held":n==0?"up to date with release "+S(up,"release"):n+" update"+(n==1?"":"s")+" available (release "+S(up,"release")+")");}
            return line;
        }
        int sharedInFlight;readonly List<Func<Task>> sharedPending=new List<Func<Task>>();
        async Task SaveShared(Dictionary<string,object> request){
            bool failed=false;sharedInFlight++;
            try{var r=await Task.Run(()=>Backend("core-settings",request));Log(S(r,"message"));Text("SettingsNote",S(r,"message"));
                if(request.ContainsKey("changes")){sharedChanged=true;UpdateStart();await RecheckPrepared();}}
            catch(Exception ex){Text("SettingsNote",ex.Message);failed=true;}
            finally{sharedInFlight--;}
            if(failed){await RefreshLibraryQuietly();if(sharedInFlight==0&&sharedPending.Count==0)BuildModuleSettings();}  // show what is really saved
        }
        // Codex review: after a save, whether the prepared build still matches is the core's answer
        // (moving a setting back to its prepared value makes Start ready again).
        async Task RecheckPrepared(){
            try{var r=await Task.Run(()=>Backend("core-prepared-current",null));if(sharedInFlight<=1&&sharedPending.Count==0){state["preparedCoreCurrent"]=r.ContainsKey("preparedCoreCurrent")?r["preparedCoreCurrent"]:null;sharedChanged=false;UpdateStart();}}
            catch(Exception){}
        }
        async Task FlushShared(){
            foreach(var flush in sharedPending.ToArray())await flush();
            for(int i=0;i<600&&sharedInFlight>0;i++)await Task.Delay(50);
        }
        static int StepDecimals(double step){return Math.Min(10,Math.Max(0,(int)Math.Ceiling(-Math.Log10(step)-1e-9)));}
        static double OnGrid(Dictionary<string,object> st,double v){
            double min=Convert.ToDouble(st["min"],CultureInfo.InvariantCulture),max=Convert.ToDouble(st["max"],CultureInfo.InvariantCulture),step=Convert.ToDouble(st["step"],CultureInfo.InvariantCulture);
            var snapped=Math.Round(min+Math.Round((v-min)/step)*step,StepDecimals(step));return Math.Min(max,Math.Max(min,snapped));
        }
        static string RangeText(Dictionary<string,object> st,double v){
            if(S(st,"offLabel")!=""&&v<=Convert.ToDouble(st["min"],CultureInfo.InvariantCulture))return S(st,"offLabel");
            int d=StepDecimals(Convert.ToDouble(st["step"],CultureInfo.InvariantCulture));
            return S(st,"prefix")+v.ToString(d==0?"0":"0."+new string('0',d),CultureInfo.InvariantCulture)+S(st,"suffix");
        }
        // JSON values keep their type: option 1 and option "1" are different.
        static bool SameValue(object a,object b){
            if(a==null||b==null)return a==b;
            if((a is string)!=(b is string))return false;
            if(a is string)return (string)a==(string)b;
            return Convert.ToDecimal(a,CultureInfo.InvariantCulture)==Convert.ToDecimal(b,CultureInfo.InvariantCulture);
        }
        // Controls built from each installed module's mod.json (range, toggle, choice). Values are the
        // shared settings; a change is validated and saved by the backend, field by field.
        void BuildModuleSettings(){
            var g=D(state,"gameSettings");
            foreach(string n in new[]{"GraphicsModules","OtherModules","ToolsModules"})E<StackPanel>(n).Children.Clear();
            var gen=D(g,"general");E<CheckBox>("AutoUpdate").IsChecked=S(gen,"autoUpdate")!="False";E<CheckBox>("AutoUpdate").IsEnabled=gen.Count>0;
            E<Button>("CheckUpdates").IsEnabled=gen.Count>0;E<Button>("OpenModsFolder").IsEnabled=S(gen,"modDir")!="";
            Text("CoreStatus",gen.Count>0||S(g,"coreVersion")!=""?CoreLine():"The LUK.GG core was not found. Install it with the official installer.");
            string lastSection=null;
            foreach(var m in L(g,"modules").Cast<Dictionary<string,object>>()){
                string section=S(m,"section");var panel=E<StackPanel>(section=="Graphics"?"GraphicsModules":section=="Tools"?"ToolsModules":"OtherModules");
                if(panel.Name=="OtherModules"&&section!=lastSection){panel.Children.Add(new TextBlock{Text=section.ToUpperInvariant(),Style=(Style)Window.FindResource("Label"),Margin=new Thickness(0,14,0,4)});lastSection=section;}
                if(S(m,"error")!=""){panel.Children.Add(Para(S(m,"name")+": "+S(m,"error"),11,"#E8C77A"));continue;}
                foreach(var st in L(m,"settings").Cast<Dictionary<string,object>>())panel.Children.Add(ModuleControl(m,st));
                var unsupported=L(m,"unsupported").Cast<object>().Select(o=>Convert.ToString(o,CultureInfo.InvariantCulture)).ToArray();
                if(unsupported.Length>0)panel.Children.Add(Para(S(m,"name")+": "+String.Join(", ",unsupported)+" can only be changed in the official launcher.",11,"#A9C2D8"));
            }
        }
        FrameworkElement ModuleControl(Dictionary<string,object> m,Dictionary<string,object> st){
            string mod=S(m,"id"),key=S(st,"key"),label=S(st,"label"),hint=S(st,"hint");string type=S(st,"type");
            Func<object,Task> save=v=>SaveShared(new Dictionary<string,object>{{"changes",new object[]{new Dictionary<string,object>{{"modId",mod},{"key",key},{"value",v}}}}});
            var tip=(hint!=""?hint+Environment.NewLine+Environment.NewLine:"")+S(m,"name")+" "+S(m,"version")+" (LUK.GG module)";
            if(type=="toggle"){var box=new CheckBox{Content=label,IsChecked=S(st,"value")=="True",ToolTip=tip};AutomationProperties.SetName(box,label);
                box.Click+=async(s,e)=>{await save(box.IsChecked==true);};return box;}
            var stack=new StackPanel{Margin=new Thickness(0,8,0,2),ToolTip=tip};
            if(type=="choice"){stack.Children.Add(new TextBlock{Text=label,Foreground=new SolidColorBrush(Color.FromRgb(197,212,228)),TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,0,0,4)});
                var combo=new ComboBox();AutomationProperties.SetName(combo,label);object current=st["value"];
                foreach(var o in L(st,"options").Cast<Dictionary<string,object>>()){var item=new ComboBoxItem{Content=S(o,"label"),Tag=o["value"]};combo.Items.Add(item);if(combo.SelectedItem==null&&SameValue(o["value"],current))combo.SelectedItem=item;}
                bool built=false;combo.SelectionChanged+=async(s,e)=>{var item=combo.SelectedItem as ComboBoxItem;if(item!=null&&!filling&&built)await save(item.Tag);};built=true;stack.Children.Add(combo);return stack;}
            double min=Convert.ToDouble(st["min"],CultureInfo.InvariantCulture),max=Convert.ToDouble(st["max"],CultureInfo.InvariantCulture),step=Convert.ToDouble(st["step"],CultureInfo.InvariantCulture),value=Convert.ToDouble(st["value"],CultureInfo.InvariantCulture);
            var head=new DockPanel();var shown=new TextBlock{Text=RangeText(st,value),Foreground=new SolidColorBrush(Color.FromRgb(217,230,244)),Margin=new Thickness(8,0,0,0)};DockPanel.SetDock(shown,Dock.Right);
            head.Children.Add(shown);head.Children.Add(new TextBlock{Text=label,Foreground=new SolidColorBrush(Color.FromRgb(197,212,228)),TextWrapping=TextWrapping.Wrap});stack.Children.Add(head);
            var slider=new Slider{Minimum=min,Maximum=max,SmallChange=step,LargeChange=Math.Max(step,Math.Round((max-min)/20/step)*step),TickFrequency=step,IsSnapToTickEnabled=true,Value=value};
            AutomationProperties.SetName(slider,label);stack.Children.Add(slider);
            var timer=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(700)};double saved=value;
            Func<Task> flush=null;
            flush=async()=>{timer.Stop();sharedPending.Remove(flush);var v=OnGrid(st,slider.Value);if(Math.Abs(v-saved)<step/2)return;saved=v;
                await save(Math.Abs(v-Math.Round(v))<1e-9&&Math.Abs(v)<9e15?(object)(long)Math.Round(v):(object)v);};
            timer.Tick+=async(s,e)=>{await flush();};
            slider.ValueChanged+=(s,e)=>{shown.Text=RangeText(st,OnGrid(st,slider.Value));timer.Stop();timer.Start();if(!sharedPending.Contains(flush))sharedPending.Add(flush);};
            if(hint!="")stack.Children.Add(new TextBlock{Text=hint.Split('\n')[0],Style=(Style)Window.FindResource("Hint"),FontSize=11,TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,2,0,0)});
            return stack;
        }
        string IdleTitle(){return Playing()?"PLAYING":RecoveryNote()!=null?"RECOVERY NEEDED":"READY";}
        string RecoveryNote(){var r=D(state,"recovery");var m=S(r,"message");return String.IsNullOrEmpty(m)?null:m;}
        static Dictionary<string,object>D(IDictionary<string,object>d,string k){object v;return d!=null&&k!=null&&d.TryGetValue(k,out v)&&v is Dictionary<string,object>?(Dictionary<string,object>)v:new Dictionary<string,object>();}
        static string S(IDictionary<string,object>d,string k){object v;return d!=null&&k!=null&&d.TryGetValue(k,out v)&&v!=null?Convert.ToString(v,CultureInfo.InvariantCulture):"";}
        static IEnumerable<object>L(IDictionary<string,object>d,string k){object v;if(d==null||k==null||!d.TryGetValue(k,out v)||v==null||v is string)return new object[0];return ((IEnumerable)v).Cast<object>();}
    }
}
